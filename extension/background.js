import { failActive, forNextPopup, isActive, upsert } from "./lib/downloads.js";
import { addStream } from "./lib/streams.js";

const HOST = "io.github.saarcos.video_downloader";
const STREAM_URLS = ["*://*/*.m3u8*", "*://*/*.mpd*"];
const SENT_HEADERS = ["referer", "origin", "user-agent"];
const HELPER_STOPPED = "The helper stopped before the download finished.";

// --- Session storage. Updates run one at a time so that none is lost. ---

let lastUpdate = Promise.resolve();

function update(key, initial, change) {
  lastUpdate = lastUpdate.then(async () => {
    const stored = await chrome.storage.session.get(key);
    await chrome.storage.session.set({ [key]: change(stored[key] ?? initial) });
  }).catch(console.error);
  return lastUpdate;
}

const updateDownloads = (change) => update("downloads", [], change);

// A new service worker has no helper, so a download that still looks active is dead.
updateDownloads((downloads) => failActive(downloads, HELPER_STOPPED));

// --- Streams seen in each page of a tab ---

const tabKey = (tabId) => `streams:${tabId}`;

chrome.webRequest.onSendHeaders.addListener(
  async ({ tabId, url, requestHeaders, documentId, frameType }) => {
    if (tabId < 0) return;
    const page = frameType === "outermost_frame"
      ? documentId
      : (await chrome.webNavigation.getFrame({ tabId, frameId: 0 }))?.documentId;
    if (!page) return; // the tab closed
    const headers = Object.fromEntries(
      requestHeaders.filter((h) => SENT_HEADERS.includes(h.name.toLowerCase())).map((h) => [h.name, h.value]),
    );
    update(tabKey(tabId), {}, (pages) => addStream(pages, page, { url, headers }));
  },
  { urls: STREAM_URLS },
  ["requestHeaders", "extraHeaders"],
);

chrome.tabs.onRemoved.addListener((tabId) => chrome.storage.session.remove(tabKey(tabId)));

// --- Cookies ---

/** The cookies Chrome would send to this link, and the rest of the same site's. */
async function cookiesFor(url, tabId) {
  const stores = await chrome.cookies.getAllCookieStores();
  const storeId = stores.find((s) => s.tabIds.includes(tabId))?.id;
  // Some sites store cookies that are only valid under the page's own site. Chrome lists them apart.
  // Pages without a site of their own, such as sandboxed ones, have none and Chrome throws.
  const partitionKey = await chrome.cookies.getPartitionKey({ tabId, frameId: 0 })
    .then((result) => result.partitionKey, () => undefined);
  const find = async (filter) => (await Promise.all([
    chrome.cookies.getAll({ ...filter, storeId }),
    chrome.cookies.getAll({ ...filter, storeId, partitionKey }),
  ])).flat();
  const sent = await find({ url });
  const domains = [...new Set(sent.map((c) => c.domain.replace(/^\./, "")))];
  const site = await Promise.all(domains.map((domain) => find({ domain })));
  const unique = new Map([...sent, ...site.flat()].map((c) => [`${c.domain}|${c.path}|${c.name}`, c]));
  return [...unique.values()];
}

// --- Helper. It runs only while the popup is open or something is downloading. ---

let helper = null;
let popup = null;
const running = new Set();

function send(message) {
  if (!helper) {
    helper = chrome.runtime.connectNative(HOST);
    helper.onMessage.addListener(onHelperMessage);
    helper.onDisconnect.addListener(onHelperGone);
  }
  helper.postMessage(message);
}

function onHelperGone() {
  const error = chrome.runtime.lastError?.message ?? HELPER_STOPPED;
  helper = null;
  running.clear();
  updateDownloads((downloads) => failActive(downloads, HELPER_STOPPED));
  popup?.postMessage({ type: "helperGone", error });
}

function stopHelperIfIdle() {
  if (popup || running.size) return;
  helper?.disconnect();
  helper = null;
}

function onHelperMessage(message) {
  if (message.type === "download") {
    const { download } = message;
    updateDownloads((downloads) => upsert(downloads, download));
    if (!isActive(download)) {
      if (!popup) {
        notify(download);
        updateDownloads(forNextPopup);
      }
      running.delete(download.id);
      stopHelperIfIdle();
    }
    return;
  }
  if (message.type === "rejected") {
    running.delete(message.id);
    stopHelperIfIdle();
  }
  popup?.postMessage(message);
}

function notify({ state, title, files, error }) {
  if (state === "cancelled") return;
  chrome.notifications.create({
    type: "basic",
    iconUrl: "icons/128.png",
    title: state === "done" ? "Download finished" : "Download failed",
    message: (state === "done" ? files[0] : error) ?? title ?? "",
  });
}

async function start({ url, format, quality, codec, all, headers, tabId }) {
  const id = crypto.randomUUID();
  running.add(id);
  try {
    send({ type: "start", id, url, format, quality, codec, all, headers, cookies: await cookiesFor(url, tabId) });
  } catch (error) {
    running.delete(id);
    popup?.postMessage({ type: "rejected", id, reason: `The download could not start: ${error.message}` });
  }
}

chrome.runtime.onConnect.addListener((port) => {
  popup = port;
  port.onMessage.addListener((message) => (message.type === "start" ? start(message) : send(message)));
  port.onDisconnect.addListener(() => {
    if (popup === port) popup = null;
    updateDownloads((downloads) => downloads.filter(isActive)); // the user has seen the finished ones
    stopHelperIfIdle();
  });
});
