import { failActive, isActive, upsert } from "./lib/downloads.js";
import { streamKey } from "./lib/streams.js";

const HOST = "io.github.saarcos.video_downloader";
const STREAM_URLS = ["*://*/*.m3u8*", "*://*/*.mpd*"];
const STREAM_LIMIT = 30;
const SENT_HEADERS = ["referer", "origin", "user-agent"];
const HELPER_STOPPED = "The helper stopped before the download finished.";

// --- Session storage. Updates run one at a time so that none is lost. ---

let lastUpdate = Promise.resolve();

function update(key, change) {
  lastUpdate = lastUpdate.then(async () => {
    const stored = await chrome.storage.session.get(key);
    await chrome.storage.session.set({ [key]: change(stored[key] ?? []) });
  }).catch(console.error);
  return lastUpdate;
}

// A new service worker has no helper, so a download that still looks active is dead.
update("downloads", (downloads) => failActive(downloads, HELPER_STOPPED));

// --- Streams seen in each tab ---

const tabKey = (tabId) => `streams:${tabId}`;

chrome.webRequest.onSendHeaders.addListener(
  ({ tabId, url, requestHeaders }) => {
    if (tabId < 0) return;
    const headers = Object.fromEntries(
      requestHeaders.filter((h) => SENT_HEADERS.includes(h.name.toLowerCase())).map((h) => [h.name, h.value]),
    );
    update(tabKey(tabId), (streams) => {
      const others = streams.filter((s) => streamKey(s.url) !== streamKey(url));
      return [...others, { url, headers }].slice(-STREAM_LIMIT);
    });
  },
  { urls: STREAM_URLS },
  ["requestHeaders", "extraHeaders"],
);

chrome.webRequest.onBeforeRequest.addListener(
  ({ tabId }) => { update(tabKey(tabId), () => []); },
  { urls: ["<all_urls>"], types: ["main_frame"] },
);

chrome.tabs.onRemoved.addListener((tabId) => chrome.storage.session.remove(tabKey(tabId)));

// --- Cookies ---

/** The cookies Chrome would send to this link, and the rest of the same site's. */
async function cookiesFor(url, tabId) {
  const stores = await chrome.cookies.getAllCookieStores();
  const storeId = stores.find((s) => s.tabIds.includes(tabId))?.id;
  const sent = await chrome.cookies.getAll({ url, storeId });
  const domains = [...new Set(sent.map((c) => c.domain.replace(/^\./, "")))];
  const site = await Promise.all(domains.map((domain) => chrome.cookies.getAll({ domain, storeId })));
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
  update("downloads", (downloads) => failActive(downloads, HELPER_STOPPED));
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
    update("downloads", (downloads) => upsert(downloads, download));
    if (!isActive(download)) {
      if (!popup) notify(download);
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

async function start({ url, format, all, headers, tabId }) {
  const id = crypto.randomUUID();
  running.add(id);
  send({ type: "start", id, url, format, all, headers, cookies: await cookiesFor(url, tabId) });
}

chrome.runtime.onConnect.addListener((port) => {
  popup = port;
  port.onMessage.addListener((message) => (message.type === "start" ? start(message) : send(message)));
  port.onDisconnect.addListener(() => {
    if (popup === port) popup = null;
    stopHelperIfIdle();
  });
});
