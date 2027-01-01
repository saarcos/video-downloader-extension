import CODECS from "../codecs.json" with { type: "json" };
import FORMATS from "../formats.json" with { type: "json" };

export const VIDEO_CODECS = Object.keys(CODECS);
export const AUDIO_FORMATS = Object.keys(FORMATS).filter((format) => format !== "video");
export const DEFAULT_CHOICE = { kind: "video", audio: "mp3", codec: null, limits: {} };

/** The quality limits of a format from lowest to best, which is null. Empty if it has no limits. */
export const limitsOf = (format) => (FORMATS[format].length ? [...FORMATS[format].toReversed(), null] : []);

/** What a choice downloads. A quality of null is the best one, and a codec of null is any. Ignores saved values that are no longer offered. */
export function selected({ kind, audio, codec, limits }) {
  const format = kind === "video" ? "video" : AUDIO_FORMATS.includes(audio) ? audio : "mp3";
  const quality = FORMATS[format].includes(limits[format]) ? limits[format] : null;
  return { format, quality, codec: format === "video" && VIDEO_CODECS.includes(codec) ? codec : null };
}

export const formatName = (format) =>
  ({ video: "Video", opus: "Opus", original: "Original" })[format] ?? format.toUpperCase();

export const codecName = (codec) => codec.toUpperCase().replace("H26", "H.26");

export function describe({ format, quality, codec }) {
  const text = describeQuality(format, quality);
  return codec ? `${text}, ${codecName(codec)}` : text;
}

function describeQuality(format, quality) {
  if (format === "original") return "original audio";
  const name = format === "video" ? "video" : formatName(format);
  if (quality) return format === "video" ? `${name}, up to ${quality}p` : `${name}, ${quality} kbps`;
  return FORMATS[format].length ? `${name}, best quality` : name;
}
