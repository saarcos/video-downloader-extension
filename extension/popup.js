import { isActive } from "./lib/downloads.js";
import {
  AUDIO_FORMATS, codecName, DEFAULT_CHOICE, describe, formatName, limitsOf, selected, VIDEO_CODECS,
} from "./lib/formats.js";
import { pictureOf } from "./lib/picture.js";
import { readPlaylist, withoutVariants } from "./lib/streams.js";

const PLAYLIST_TIMEOUT_MS = 4000;
const HINTS = {
  video: "",
  list: "This is a list. One click downloads its first video.",
  refused: "yt-dlp does not support this site, for example because of DRM.",
  unknown: "No video recognized on this page. Open the video's own page, or play it and reopen this window.",
};
// Only what the user would not expect
const AUDIO_NOTES = {
  m4a: "Kept without conversion when the site already uses AAC.",
  opus: "Small files. Kept without conversion when the site already uses Opus.",
  flac: "Lossless format, so a larger file. It cannot sound better than the site's audio.",
  wav: "Uncompressed, so a very large file. It cannot sound better than the site's audio.",
  original: "The site's own audio, without conversion when possible.",
};
const CODEC_NOTES = {
  h264: "Plays on every device. YouTube has it only up to 1080p.",
  h265: "Smaller files than H.264. Few sites have it.",
  vp9: "Smaller files than H.264. Common on YouTube.",
  av1: "The smallest files. Older devices cannot play it well.",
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

function startDownload(request) {
  $("notice").hidden = true;
  background.postMessage({ type: "start", tabId: tab.id, ...selected(choice), ...request });
}

// --- Format and quality. The last choice is remembered. ---

let choice = { ...DEFAULT_CHOICE, ...(await chrome.storage.local.get("choice")).choice };

function choose(change) {
  choice = { ...choice, ...change };
  chrome.storage.local.set({ choice });
  showChoice();
}

const limitLabel = (limit) =>
  limit === null ? "Best" : limit === 2160 ? "4K" : choice.kind === "video" ? `${limit}p` : `${limit}`;

function showChoice() {
  const { format, quality, codec } = selected(choice);
  for (const radio of $("kinds").elements) radio.checked = radio.value === choice.kind;
  $("video-codec").hidden = format !== "video";
  $("audio-format").hidden = format === "video";
  $("video-codec").value = codec ?? "";
  $("audio-format").value = format;
  $("choice-note").textContent = codec
    ? `${CODEC_NOTES[codec]} If this video does not have it, you get another codec.`
    : AUDIO_NOTES[format] ?? "";
  showLimits(format, quality);
  showDownloads();
}

function showLimits(format, quality) {
  const limits = limitsOf(format);
  const pick = (limit) => choose({ limits: { ...choice.limits, [format]: limit } });
  const position = (i) => `${(i / (limits.length - 1)) * 100}%`;
  $("limit-row").classList.toggle("off", limits.length === 0);
  if (!limits.length) return;
  const at = limits.indexOf(quality);
  const input = $("limit");
  input.max = limits.length - 1;
  input.value = at;
  input.style.setProperty("--filled", position(at));
  input.ariaValueText = describe({ format, quality });
  input.oninput = () => pick(limits[input.value]);
  $("limit-stops").replaceChildren(...limits.map((limit, i) => {
    const stop = element("span", { textContent: limitLabel(limit), className: i === at ? "on" : "", onclick: () => pick(limit) });
    stop.style.setProperty("--at", position(i));
    return stop;
  }));
}

$("video-codec").append(new Option("Any codec", ""), ...VIDEO_CODECS.map((codec) => new Option(codecName(codec), codec)));
$("audio-format").append(...AUDIO_FORMATS.map((format) => new Option(formatName(format), format)));
$("kinds").onchange = ({ target }) => choose({ kind: target.value });
$("video-codec").onchange = ({ target }) => choose({ codec: target.value || null });
$("audio-format").onchange = ({ target }) => choose({ audio: target.value });

// --- What this page offers ---

let page = null;
let streamCount = 0;

function showHint(text) {
  $("page-hint").textContent = text;
  $("page-hint").hidden = !text;
}

function showPage() {
  if (!page) return;
  const useStreams = !page.extractor && streamCount > 0;
  const canDownload = page.kind !== "refused" && !useStreams;
  showHint(useStreams ? "Choose the quality, then one of the streams below." : HINTS[page.kind]);
  $("page-options").hidden = !canDownload;
  $("main").classList.toggle("no-choice", !canDownload && streamCount === 0);
  if (useStreams) $("streams").open = true;
  showDownloads();
}

async function showPicture() {
  const url = await pictureOf(tab.id);
  const image = $("picture").firstElementChild;
  const noPicture = () => $("main").classList.add("no-picture");
  if (!url) return noPicture();
  image.onload = () => { image.hidden = false; };
  image.onerror = noPicture;
  image.referrerPolicy = "no-referrer";
  image.src = url;
}

function showSite() {
  $("page-title").textContent = tab.title;
  $("site-name").textContent = new URL(tab.url).hostname.replace(/^www\./, "");
  if (!tab.favIconUrl) return;
  $("site-logo").onload = () => { $("site-logo").hidden = false; };
  $("site-logo").src = tab.favIconUrl;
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
      element("div", { className: "row" },
        element("span", { className: "muted", textContent: details }),
        element("button", { textContent: "Download", onclick: () => startDownload({ url, headers }) })));
  }));
}

// --- Downloads ---

let downloads = (await chrome.storage.session.get("downloads")).downloads ?? [];

const progressText = (d) =>
  STATE_LABELS[d.state] + (d.state === "downloading" && d.percent !== null ? ` ${d.percent}%` : "");

const cancel = (d) => background.postMessage({ type: "cancel", id: d.id });

/** The button shows the download it started. The list shows the others. */
function showDownloads() {
  const chosen = describe(selected(choice));
  const own = downloads.find((d) => isActive(d) && d.url === tab.url && describe(d) === chosen);
  showButton(own, chosen);
  showList(downloads.filter((d) => d !== own));
}

function showButton(own, chosen) {
  const button = $("download");
  button.disabled = !page || Boolean(own);
  button.textContent = own ? progressText(own) : page ? `Download ${chosen}` : "Checking this page…";
  button.style.setProperty("--filled", `${own?.percent ?? 0}%`);
  $("cancel").hidden = !own;
  $("cancel").onclick = () => cancel(own);
}

function showList(items) {
  $("downloads").hidden = items.length === 0;
  $("download-list").replaceChildren(...items.map((d) => {
    const status = element("div", { className: "row" },
      element("span", { className: "muted", textContent: `${progressText(d)}, ${describe(d)}` }));
    const item = element("li", {},
      element("div", { className: "name", textContent: d.files[0] ?? d.title ?? d.url }), status);
    item.dataset.state = d.state;
    if (isActive(d)) {
      status.append(element("button", { textContent: "Cancel", onclick: () => cancel(d) }));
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
  if (changes.downloads) {
    downloads = changes.downloads.newValue;
    showDownloads();
  }
  if (changes[`streams:${tab.id}`]) showStreams();
});

$("open-folder").onclick = () => background.postMessage({ type: "openFolder" });
$("download").onclick = () => startDownload({ url: tab.url, all: $("all").checked });
showSite();
showChoice();
if (/^https?:/.test(tab.url)) {
  background.postMessage({ type: "probe", url: tab.url });
  showPicture();
  showStreams();
} else {
  $("main").classList.add("no-picture", "no-choice");
  $("page-options").hidden = true;
  showHint("Open a page with a video first.");
}
