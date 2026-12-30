import { isActive } from "./lib/downloads.js";
import { readPlaylist, withoutVariants } from "./lib/streams.js";

const PLAYLIST_TIMEOUT_MS = 4000;
const HINTS = {
  video: ({ extractor }) => `Supported site: ${extractor}`,
  list: ({ extractor }) => `This is a list (${extractor}). One click downloads its first video.`,
  refused: () => "yt-dlp does not support this site, for example because of DRM.",
  unknown: () => "No video recognized on this page. Open the video's own page, or play it and reopen this window.",
};
const STATE_LABELS = {
  starting: "Starting…",
  downloading: "Downloading",
  converting: "Converting…",
  done: "Done",
  failed: "Failed",
  cancelled: "Cancelled",
};

const $ = (id) => document.getElementById(id);

function element(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

/** The tab to download from. The end-to-end tests open this page in a tab of its own and pass ?tab. */
async function currentTab() {
  const given = new URLSearchParams(location.search).get("tab");
  if (given) return chrome.tabs.get(Number(given));
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab;
}

const tab = await currentTab();
const background = chrome.runtime.connect();

function formatButtons(getRequest) {
  return [["Video", "video"], ["MP3", "mp3"]].map(([label, format]) =>
    element("button", {
      textContent: label,
      className: format === "video" ? "primary" : "",
      onclick: () => {
        $("notice").hidden = true;
        background.postMessage({ type: "start", format, tabId: tab.id, ...getRequest() });
      },
    }));
}

let page = null;
let streamCount = 0;

function showPage() {
  if (!page) return;
  const useStreams = !page.extractor && streamCount > 0;
  const canDownload = page.kind !== "refused" && !useStreams;
  $("page-hint").textContent = useStreams ? "Choose what to download from this page:" : HINTS[page.kind](page);
  $("page-options").hidden = !canDownload;
  if (useStreams) $("streams").open = true;
}

async function describeStream(stream) {
  try {
    const response = await fetch(stream.url, { credentials: "include", signal: AbortSignal.timeout(PLAYLIST_TIMEOUT_MS) });
    return { ...stream, ...readPlaylist(await response.text(), stream.url) };
  } catch {
    return { ...stream, links: [], height: null }; // still downloadable, only without details
  }
}

async function showStreams() {
  const key = `streams:${tab.id}`;
  const [{ documentId }, stored] = await Promise.all([
    chrome.webNavigation.getFrame({ tabId: tab.id, frameId: 0 }),
    chrome.storage.session.get(key),
  ]);
  const found = stored[key]?.[documentId] ?? [];
  const streams = withoutVariants(await Promise.all(found.map(describeStream)));
  streamCount = streams.length;
  showPage();
  $("streams").hidden = streams.length === 0;
  $("streams-summary").textContent = `Streams played on this page (${streams.length})`;
  $("stream-list").replaceChildren(...streams.map(({ url, headers, height }) => {
    const { hostname, pathname } = new URL(url);
    const details = height ? `${hostname}, ${height}p` : hostname;
    return element("li", {},
      element("div", { className: "name", textContent: pathname.split("/").pop() }),
      element("div", { className: "muted", textContent: details }),
      element("div", { className: "actions" }, ...formatButtons(() => ({ url, headers }))));
  }));
}

function showDownloads(downloads) {
  $("downloads").hidden = downloads.length === 0;
  $("download-list").replaceChildren(...downloads.map((d) => {
    const percent = d.state === "downloading" && d.percent !== null ? ` ${d.percent}%` : "";
    const status = element("div", { className: "row" },
      element("span", { className: "muted", textContent: `${STATE_LABELS[d.state]}${percent}, ${d.format}` }));
    const item = element("li", {},
      element("div", { className: "name", textContent: d.files[0] ?? d.title ?? d.url }), status);
    item.dataset.state = d.state;
    if (isActive(d)) {
      status.append(element("button", {
        textContent: "Cancel",
        onclick: () => background.postMessage({ type: "cancel", id: d.id }),
      }));
      const progress = element("progress", { max: 100 });
      if (d.percent !== null) progress.value = d.percent;
      item.append(progress);
    }
    if (d.error) item.append(element("div", { className: "error", textContent: d.error }));
    return item;
  }));
}

background.onMessage.addListener((message) => {
  if (message.type === "probe") {
    page = message;
    showPage();
  }
  if (message.type === "rejected") {
    $("notice").textContent = message.reason;
    $("notice").hidden = false;
  }
  if (message.type === "helperGone") {
    $("setup").hidden = false;
    $("main").hidden = true;
    $("setup-error").textContent = message.error;
  }
});

chrome.storage.onChanged.addListener((changes) => {
  if (changes.downloads) showDownloads(changes.downloads.newValue);
  if (changes[`streams:${tab.id}`]) showStreams();
});

$("open-folder").onclick = () => background.postMessage({ type: "openFolder" });
$("page-title").textContent = tab.title;
$("page-actions").append(...formatButtons(() => ({ url: tab.url, all: $("all").checked })));
if (/^https?:/.test(tab.url)) {
  background.postMessage({ type: "probe", url: tab.url });
  showStreams();
} else {
  $("page-hint").textContent = "Open a page with a video first.";
}
showDownloads((await chrome.storage.session.get("downloads")).downloads ?? []);
