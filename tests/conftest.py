"""A local site with a protected HLS stream. Nothing here reaches the internet."""
import subprocess
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

PAGE = b"""<!doctype html><title>Test player</title>
<script>fetch("/hls/master.m3u8").then(r => r.text()).then(t => document.title = "Playing")</script>"""


class Site(SimpleHTTPRequestHandler):
    def __init__(self, *args, state, **kwargs):
        self.state = state
        super().__init__(*args, **kwargs)

    def do_GET(self):
        if self.path == "/watch":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Set-Cookie", "session=letmein; Path=/; HttpOnly")
            self.end_headers()
            self.wfile.write(PAGE)
            return
        if self.path.startswith("/hls/"):
            allowed = "session=letmein" in self.headers.get("Cookie", "")
            if not allowed or not self.headers.get("Referer", "").endswith("/watch"):
                self.send_error(403)
                return
        if self.path.endswith(".ts"):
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
    return root


@pytest.fixture
def site(media):
    state = SimpleNamespace(segment_delay=0)
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Site, directory=media, state=state))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()


def streams_in(path):
    """Codec types in a media file, such as {'video', 'audio'}."""
    output = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name", "-of", "csv=p=0", path],
                            capture_output=True, text=True, check=True).stdout
    return {tuple(line.split(",")) for line in output.split()}
