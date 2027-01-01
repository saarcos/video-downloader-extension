import assert from "node:assert/strict";
import { test } from "node:test";
import { failActive, forNextPopup, upsert } from "../extension/lib/downloads.js";
import { describe, selected } from "../extension/lib/formats.js";
import { addStream, readPlaylist, withoutVariants } from "../extension/lib/streams.js";

const MASTER = `#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",URI="audio/en.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=1,RESOLUTION=640x360
low.m3u8?token=1
#EXT-X-STREAM-INF:BANDWIDTH=2,RESOLUTION=1920x1080
/other/high.m3u8`;

test("a master playlist gives its links and its best resolution", () => {
  assert.deepEqual(readPlaylist(MASTER, "https://cdn.test/v/master.m3u8"), {
    links: ["https://cdn.test/v/audio/en.m3u8", "https://cdn.test/v/low.m3u8?token=1", "https://cdn.test/other/high.m3u8"],
    height: 1080,
  });
});

test("qualities of a master are hidden and unrelated streams are kept", () => {
  const master = { url: "https://cdn.test/v/master.m3u8", links: ["https://cdn.test/v/low.m3u8?token=1"] };
  const low = { url: "https://cdn.test/v/low.m3u8?token=2", links: [] };
  const unrelated = { url: "https://cdn.test/w/low.m3u8", links: [] };
  assert.deepEqual(withoutVariants([master, low, unrelated]), [master, unrelated]);
});

test("the next popup shows only running downloads and unseen errors", () => {
  const downloads = ["downloading", "done", "failed", "cancelled"].map((state) => ({ id: state, state }));
  assert.deepEqual(forNextPopup(downloads).map((d) => d.id), ["downloading", "failed"]);
});

test("an update replaces the download and a new one goes first", () => {
  let downloads = upsert([{ id: "a", state: "starting" }], { id: "a", state: "done" });
  downloads = upsert(downloads, { id: "b", state: "starting" });
  assert.deepEqual(downloads, [{ id: "b", state: "starting" }, { id: "a", state: "done" }]);
});

test("losing the helper fails only what was running", () => {
  const result = failActive([{ id: "a", state: "converting" }, { id: "b", state: "done" }], "gone");
  assert.deepEqual(result, [{ id: "a", state: "failed", error: "gone" }, { id: "b", state: "done" }]);
});

test("a stream requested again appears once, with its latest link", () => {
  let pages = addStream({}, "A", { url: "https://cdn.test/a.m3u8?token=1" });
  pages = addStream(pages, "A", { url: "https://cdn.test/a.m3u8?token=2" });
  assert.deepEqual(pages, { A: [{ url: "https://cdn.test/a.m3u8?token=2" }] });
});

test("a tab remembers the streams of its latest pages only", () => {
  let pages = {};
  for (let i = 0; i < 30; i++) pages = addStream(pages, `page${i}`, { url: "https://cdn.test/a.m3u8" });
  assert.ok(pages.page29 && pages.page28);
  assert.ok(!pages.page0);
});

test("each format keeps its own quality", () => {
  const limits = { video: 720, mp3: 192 };
  assert.deepEqual(selected({ kind: "video", audio: "mp3", limits }), { format: "video", quality: 720, codec: null });
  assert.deepEqual(selected({ kind: "audio", audio: "mp3", limits }), { format: "mp3", quality: 192, codec: null });
  assert.deepEqual(selected({ kind: "audio", audio: "flac", limits }), { format: "flac", quality: null, codec: null });
});

test("a saved choice that is no longer offered falls back to a valid one", () => {
  assert.deepEqual(selected({ kind: "audio", audio: "gone", limits: { mp3: 999 } }), { format: "mp3", quality: null, codec: null });
});

test("a choice is described with its limit", () => {
  assert.equal(describe({ format: "video", quality: 720 }), "video, up to 720p");
  assert.equal(describe({ format: "mp3", quality: null }), "MP3, best quality");
  assert.equal(describe({ format: "flac", quality: null }), "FLAC");
});

test("the codec applies only to video, and only if it is offered", () => {
  const choice = { audio: "mp3", limits: {} };
  assert.equal(selected({ ...choice, kind: "video", codec: "av1" }).codec, "av1");
  assert.equal(selected({ ...choice, kind: "audio", codec: "av1" }).codec, null);
  assert.equal(selected({ ...choice, kind: "video", codec: "gone" }).codec, null);
  assert.equal(describe({ format: "video", quality: 720, codec: "h264" }), "video, up to 720p, H.264");
});
