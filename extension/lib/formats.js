import FORMATS from "../formats.json" with { type: "json" };

export const VIDEO_LIMITS = FORMATS.video;
export const MP3_LIMITS = FORMATS.mp3;
export const AUDIO_FORMATS = Object.keys(FORMATS).filter((format) => format !== "video");
export const DEFAULT_CHOICE = { kind: "video", audio: "mp3", limits: {} };

/** What a choice downloads. A quality of null is the best one. Ignores saved values that are no longer offered. */
export function selected({ kind, audio, limits }) {
  const format = kind === "video" ? "video" : AUDIO_FORMATS.includes(audio) ? audio : "mp3";
  const quality = FORMATS[format].includes(limits[format]) ? limits[format] : null;
  return { format, quality };
}

export const formatName = (format) =>
  ({ video: "Video", opus: "Opus", original: "Original" })[format] ?? format.toUpperCase();

export function describe({ format, quality }) {
  if (format === "original") return "original audio";
  const name = format === "video" ? "video" : formatName(format);
  if (quality) return format === "video" ? `${name}, up to ${quality}p` : `${name}, ${quality} kbps`;
  return FORMATS[format].length ? `${name}, best quality` : name;
}
