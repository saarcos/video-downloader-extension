import { isActive } from "./lib/downloads.js";
import {
  AUDIO_FORMATS, codecName, DEFAULT_CHOICE, describe, formatName, MP3_LIMITS, selected, VIDEO_CODECS, VIDEO_LIMITS,
} from "./lib/formats.js";
import { readPlaylist, withoutVariants } from "./lib/streams.js";

const PLAYLIST_TIMEOUT_MS = 4000;
const HINTS = {
  video: ({ extractor }) => `Supported site: ${extractor}`,
  list: ({ extractor }) => `This is a list (${extractor}). One click downloads its first video.`,
  refused: () => "yt-dlp does not support this site, for example because of DRM.",
  unknown: () => "No video recognized on this page. Open the video's own page, or play it and reopen this window.",
};
const AUDIO_NOTES = {
  mp3: "Plays on every device.",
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

function addRadios(group, options) {
  $(group).append(...options.map(({ label, name = label, step = 0, checked, pick }) => {
    const input = element("input", { type: "radio", name: group, ariaLabel: name, checked, onchange: pick });
    const option = element("label", { title: name }, input, label);
    option.style.setProperty("--step", step);
    return option;
  }));
}

function addLimits(group, format, limits, label, name) {
  const current = choice.limits[format] ?? null;
  addRadios(group, limits.map((limit, step) => ({
    label: limit ? label(limit) : "Best",
    name: limit ? name(limit) : "Best quality",
    step,
    checked: limit === current,
    pick: () => choose({ limits: { ...choice.limits, [format]: limit } }),
  })));
}

function showChoice() {
  const { format, codec } = selected(choice);
  $("video-options").hidden = format !== "video";
  $("audio-options").hidden = format === "video";
  $("mp3-limits").hidden = format !== "mp3";
  $("codec-note").textContent = codec
    ? `${CODEC_NOTES[codec]} If this video does not have it, you get another codec.`
    : "yt-dlp chooses the codec with the best quality.";
  $("audio-note").textContent = AUDIO_NOTES[format] ?? "";
  $("download").textContent = `Download ${describe(selected(choice))}`;
}

addRadios("kinds", [["Video", "video"], ["Audio", "audio"]].map(([label, kind]) => (
  { label, checked: choice.kind === kind, pick: () => choose({ kind }) })));
addLimits("video-limits", "video", [null, ...VIDEO_LIMITS],
  (height) => (height === 2160 ? "4K" : `${height}p`), (height) => `Up to ${height}p`);
addRadios("video-codecs", [null, ...VIDEO_CODECS].map((codec) => ({
  label: codec ? codecName(codec) : "Any",
  name: codec ? codecName(codec) : "Any codec",
  checked: codec === selected({ ...choice, kind: "video" }).codec,
  pick: () => choose({ codec }),
})));
addRadios("audio-formats", AUDIO_FORMATS.map((audio) => (
  { label: formatName(audio), checked: choice.audio === audio, pick: () => choose({ audio }) })));
addLimits("mp3-limits", "mp3", [...MP3_LIMITS.toReversed(), null], String, (kbps) => `${kbps} kbps`);
showChoice();

// --- What this page offers ---

let page = null;
let streamCount = 0;

function showPage() {
  if (!page) return;
  const useStreams = !page.extractor && streamCount > 0;
  const canDownload = page.kind !== "refused" && !useStreams;
  $("page-hint").textContent = useStreams ? "Choose the quality, then one of the streams below." : HINTS[page.kind](page);
  $("page-options").hidden = !canDownload;
  $("choice").hidden = !canDownload && streamCount === 0;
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
      element("div", { className: "row" },
        element("span", { className: "muted", textContent: details }),
        element("button", { textContent: "Download", onclick: () => startDownload({ url, headers }) })));
  }));
}

function showDownloads(downloads) {
  $("downloads").hidden = downloads.length === 0;
  $("download-list").replaceChildren(...downloads.map((d) => {
    const percent = d.state === "downloading" && d.percent !== null ? ` ${d.percent}%` : "";
    const status = element("div", { className: "row" },
      element("span", { className: "muted", textContent: `${STATE_LABELS[d.state]}${percent}, ${describe(d)}` }));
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
$("download").onclick = () => startDownload({ url: tab.url, all: $("all").checked });
if (/^https?:/.test(tab.url)) {
  background.postMessage({ type: "probe", url: tab.url });
  showStreams();
} else {
  $("page-hint").textContent = "Open a page with a video first.";
}
showDownloads((await chrome.storage.session.get("downloads")).downloads ?? []);
