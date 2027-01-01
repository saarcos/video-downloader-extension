/**
 * Runs inside the page, so it cannot use anything from outside.
 * Prefers the frame on screen: og:image can still be the one of the previous video on sites that do not reload.
 */
function findPicture() {
  const WIDTH = 720;

  function visibleArea(video) {
    const { left, right, top, bottom } = video.getBoundingClientRect();
    const width = Math.min(right, innerWidth) - Math.max(left, 0);
    const height = Math.min(bottom, innerHeight) - Math.max(top, 0);
    return Math.max(0, width) * Math.max(0, height);
  }

  function draw(video, width) {
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = Math.max(1, Math.round((width * video.videoHeight) / video.videoWidth));
    canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
    return canvas;
  }

  /** The frame on screen, or null if it is black or the browser does not let the page read it. */
  function currentFrame(video) {
    if (video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA || !video.videoWidth) return null;
    try {
      const sample = draw(video, 16);
      const pixels = sample.getContext("2d").getImageData(0, 0, sample.width, sample.height).data;
      const isBlack = pixels.every((value, i) => i % 4 === 3 || value < 24);
      return isBlack ? null : draw(video, WIDTH).toDataURL("image/jpeg", 0.8);
    } catch {
      return null;
    }
  }

  const videos = [...document.querySelectorAll("video")]
    .map((video) => ({ video, area: visibleArea(video) }))
    .filter(({ area }) => area > 0)
    .sort((a, b) => b.area - a.area);
  for (const { video, area } of videos) {
    const url = currentFrame(video) ?? video.poster;
    if (url) return { url, area };
  }
  const shared = document.querySelector('meta[property="og:image"], meta[name="twitter:image"]')?.content;
  return shared && window === top ? { url: new URL(shared, location.href).href, area: 0 } : null;
}

/** A picture of the video in a tab, or null. Players are often in a frame of another site, so it looks in all of them. */
export async function pictureOf(tabId) {
  try {
    const frames = await chrome.scripting.executeScript({
      target: { tabId, allFrames: true }, func: findPicture, injectImmediately: true,
    });
    const [best] = frames.map(({ result }) => result).filter(Boolean).sort((a, b) => b.area - a.area);
    return best && /^(https?:|data:image\/)/.test(best.url) ? best.url : null;
  } catch {
    return null; // Chrome does not let extensions read some pages, such as its web store
  }
}
