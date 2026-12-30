/** Identifies a stream while its signed query string changes. */
export function streamKey(url) {
  const { origin, pathname } = new URL(url);
  return origin + pathname;
}

/** Reads an HLS playlist: the playlists it links to, and its best resolution if it is a master. */
export function readPlaylist(text, baseUrl) {
  const lines = text.split(/\r?\n/).map((line) => line.trim());
  const links = [];
  let height = null;
  lines.forEach((line, i) => {
    if (line.startsWith("#EXT-X-STREAM-INF:")) {
      const next = lines.slice(i + 1).find((l) => l && !l.startsWith("#"));
      if (next) links.push(next);
      const resolution = line.match(/RESOLUTION=\d+x(\d+)/);
      if (resolution) height = Math.max(height ?? 0, Number(resolution[1]));
    } else if (line.startsWith("#EXT-X-MEDIA:")) {
      const uri = line.match(/URI="([^"]+)"/);
      if (uri) links.push(uri[1]);
    }
  });
  return { links: links.map((link) => new URL(link, baseUrl).href), height };
}

/** Removes the streams that are one quality or audio track of another stream in the list. */
export function withoutVariants(streams) {
  const variants = new Set(streams.flatMap((s) => s.links.map(streamKey)));
  return streams.filter((s) => !variants.has(streamKey(s.url)));
}
