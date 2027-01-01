"""A local site with a protected HLS stream. Nothing here reaches the internet."""
import subprocess
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

PLAYER = """<!doctype html><title>Test player</title><script type="module">
  for (const name of ["master", "low"]) await (await fetch(`/%s/${name}.m3u8`)).text();
  document.title = "Playing";
</script>"""
PLAYERS = {"/watch": PLAYER % "hls", "/watch-open": PLAYER % "open",
           "/watch-qualities": PLAYER.replace("low", "360") % "qualities"}
# A page with its own logo and a video on screen, and one with only the picture it gives to social networks
LOGO = '<link rel="icon" href="/logo.svg">'
PAGES = {
    "/clip-page": f'<title>Clip</title>{LOGO}<meta property="og:image" content="/old.svg"><video src="/clip.mp4" muted autoplay loop></video>',
    "/shared-page": f'<title>Shared</title>{LOGO}<meta property="og:image" content="/shared.svg">',
}
SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="36"><rect width="64" height="36" fill="{}"/></svg>'
QUALITIES = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=900000,RESOLUTION=1280x720,CODECS="avc1.64001f,mp4a.40.2"
720.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=300000,RESOLUTION=640x360,CODECS="avc1.64001e,mp4a.40.2"
360.m3u8
"""


class Site(SimpleHTTPRequestHandler):
    def __init__(self, *args, state, **kwargs):
        self.state = state
        super().__init__(*args, **kwargs)

    def do_GET(self):
        self.state.requests.append(self.path)
        if self.path == "/file":
            self.send_response(200)
            self.send_header("Content-Disposition", "attachment; filename=file.bin")
            self.send_header("Content-Length", "3")
            self.end_headers()
            self.wfile.write(b"abc")
            return
        if self.path in PAGES:
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(PAGES[self.path].encode())
            return
        if self.path in PLAYERS:
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Set-Cookie", "session=letmein; Path=/; HttpOnly")
            self.send_header("Set-Cookie", "embedded=partitioned-value; Path=/; Secure; SameSite=None; Partitioned")
            self.end_headers()
            self.wfile.write(PLAYERS[self.path].encode())
            return
        # /hls/ needs the session and the Referer of the player. /open/ only needs the session.
        if self.path.startswith(("/hls/", "/open/")):
            has_session = "session=letmein" in self.headers.get("Cookie", "")
            has_referer = self.headers.get("Referer", "").endswith("/watch")
            if not has_session or (self.path.startswith("/hls/") and not has_referer):
                self.send_error(403)
                return
            self.path = self.path.replace("/open/", "/hls/")
        if self.path.endswith(".ts"):
            if self.state.broken:
                self.send_error(404)
                return
            time.sleep(self.state.segment_delay)
        super().do_GET()

    def log_message(self, *args):
        pass


@pytest.fixture(scope="session")
def media(tmp_path_factory):
    root = tmp_path_factory.mktemp("site")
    (root / "hls").mkdir()
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=8:s=160x120:r=10", "-f", "lavfi", "-i", "sine=d=8",
         "-c:v", "libx264", "-g", "10", "-c:a", "aac", "-f", "hls", "-hls_time", "1", "-hls_list_size", "0",
         "-master_pl_name", "master.m3u8", "low.m3u8"], cwd=root / "hls", check=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=2:s=160x120", "-f", "lavfi", "-i", "sine=d=2",
         "-c:v", "libx264", "-c:a", "aac", "clip.mp4"], cwd=root, check=True)
    (root / "qualities").mkdir()
    for height, size in ((360, "640x360"), (720, "1280x720")):
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc=d=2:s={size}:r=10", "-f", "lavfi", "-i", "sine=d=2",
             "-c:v", "libx264", "-c:a", "aac", "-f", "hls", "-hls_list_size", "0", f"{height}.m3u8"],
            cwd=root / "qualities", check=True)
    (root / "qualities" / "master.m3u8").write_text(QUALITIES)
    (root / "codecs").mkdir()
    for height, size, encoder in ((360, "640x360", "libx264"), (720, "1280x720", "libx265")):
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc=d=2:s={size}:r=10", "-f", "lavfi", "-i", "sine=d=2",
             "-c:v", encoder, "-c:a", "aac", "-f", "hls", "-hls_list_size", "0", f"{height}.m3u8"],
            cwd=root / "codecs", check=True, stderr=subprocess.DEVNULL)
    (root / "codecs" / "master.m3u8").write_text(QUALITIES.replace("avc1.64001f", "hvc1.1.6.L93.B0"))
    for name, color in (("logo", "crimson"), ("shared", "teal"), ("old", "gray")):
        (root / f"{name}.svg").write_text(SVG.format(color))
    for episode, seconds in (("ep1", 2), ("ep2", 5)):
        (root / episode).mkdir()
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc=d={seconds}:s=160x120", "-f", "lavfi", "-i",
                        f"sine=d={seconds}", "-c:v", "libx264", "-c:a", "aac", "video.mp4"], cwd=root / episode, check=True)
    # Half an hour, so that its conversion can be interrupted. ALAC is fast to make.
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1800", "-c:a", "alac", "long.mp4"],
                   cwd=root, check=True)
    return root


@pytest.fixture
def site(media):
    state = SimpleNamespace(segment_delay=0, broken=False, requests=[])
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Site, directory=media, state=state))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()


def seconds_in(path):
    output = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                            capture_output=True, text=True, check=True).stdout
    return float(output)


def height_of(path):
    output = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=height",
                             "-of", "csv=p=0", path], capture_output=True, text=True, check=True).stdout
    return int(output.split()[0].strip(","))


def kbps_of(path):
    output = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=bit_rate", "-of", "csv=p=0", path],
                            capture_output=True, text=True, check=True).stdout
    return int(output) / 1000


def streams_in(path):
    """Codec types in a media file, such as {'video', 'audio'}."""
    output = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name", "-of", "csv=p=0", path],
                            capture_output=True, text=True, check=True).stdout
    return {tuple(line.split(",")) for line in output.split()}
