"""Runs yt-dlp and tracks the state of each download."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from session import SessionFolder
from sites import probe

# The formats the extension offers, each with its quality limits: height in pixels for video, kbps for mp3.
# The other audio formats have none, because yt-dlp ignores the bitrate when it can copy the audio unchanged.
EXTENSION = Path(__file__).parents[1] / "extension"
FORMATS = json.loads((EXTENSION / "formats.json").read_text(encoding="utf-8"))
# The video codecs the extension offers, each with a pattern for the names that sites give it
CODECS = json.loads((EXTENSION / "codecs.json").read_text(encoding="utf-8"))
# Sites often have audio that already uses these codecs. Choosing it avoids a conversion that loses quality.
SAME_CODEC = {"m4a": "aac", "opus": "opus"}
FINAL_STATES = ("done", "failed", "cancelled")
CONVERTERS = ("Merger", "ExtractAudio", "FixupM3u8")
MARK = "@@"
PARTIAL_DAYS = 7


@dataclass(frozen=True)
class Request:
    id: str
    url: str
    format: str
    quality: int | None = None  # None is the best available
    codec: str | None = None  # of the video. None is any
    all_videos: bool = False
    headers: dict = field(default_factory=dict)
    cookies: tuple = ()

    @property
    def key(self):
        return self.url, self.format, self.quality, self.codec, self.all_videos


def parse_request(message):
    """Turn a message from the extension into a Request, or raise ValueError."""
    url = message.get("url")
    if not isinstance(url, str) or urlparse(url).scheme not in ("http", "https"):
        raise ValueError("Only http and https links can be downloaded.")
    format, quality = message.get("format"), message.get("quality")
    if format not in FORMATS:
        raise ValueError(f"The format must be one of: {', '.join(FORMATS)}.")
    if quality is not None and quality not in FORMATS[format]:
        raise ValueError(f"The quality {quality} is not available for {format}.")
    codec = message.get("codec")
    if codec is not None and (format != "video" or codec not in CODECS):
        raise ValueError(f"The codec {codec} is not available for {format}.")
    return Request(
        id=str(message["id"]),
        url=url,
        format=format,
        quality=quality,
        codec=codec,
        all_videos=bool(message.get("all")),
        headers={k: v for k, v in (message.get("headers") or {}).items() if "\n" not in v and "\r" not in v},
        cookies=tuple(message.get("cookies") or ()),
    )


def is_stream(url):
    return urlparse(url).path.lower().endswith((".m3u8", ".mpd"))


def is_youtube(url):
    host = urlparse(url).hostname or ""
    return host == "youtu.be" or host == "youtube.com" or host.endswith(".youtube.com")


def cookie_attempts(request):
    """The cookies to use on each try, in order."""
    if request.cookies and is_youtube(request.url):
        # YouTube can limit accounts that download, so the session is the last resort.
        return [(), request.cookies]
    return [request.cookies]


def netscape_cookies(cookies):
    lines = ["# Netscape HTTP Cookie File"]
    for c in cookies:
        fields = (
            c["domain"],
            "FALSE" if c.get("hostOnly") else "TRUE",
            c["path"],
            "TRUE" if c.get("secure") else "FALSE",
            str(int(c.get("expirationDate") or 0)),
            c["name"],
            c["value"],
        )
        if not any(ch in f for f in fields for ch in "\t\r\n"):
            lines.append("\t".join(fields))
    return "\n".join(lines) + "\n"


def short_hash(value):
    return hashlib.sha256(repr(value).encode()).hexdigest()[:12]


class Workspace:
    """Where a download is written.

    yt-dlp works in a partial folder that belongs to one request, and moves the file out when it is
    complete. So an interrupted file never looks finished, and two downloads never share one.
    """

    def __init__(self, request, output_dir):
        # One folder per audio format: a file downloaded earlier must not count as the source of another
        # format, because yt-dlp deletes the source after converting.
        self.folder = output_dir if request.format == "video" else output_dir / request.format
        self._converted = f"*.{request.format}"
        self.partial = self.folder / ".partial" / short_hash(request.key)

    def open(self):
        self.partial.mkdir(parents=True, exist_ok=True)
        for half_converted in self.partial.glob(self._converted):
            half_converted.unlink()

    def started(self):
        """When this download first started. A resumed stream needs the same name to find its parts."""
        record = self.partial / "started.txt"
        if not record.exists():
            record.write_text(f"{datetime.now():%Y%m%d_%H%M%S}")
        return record.read_text()

    def finish(self):
        shutil.rmtree(self.partial, ignore_errors=True)
        try:
            self.partial.parent.rmdir()
        except OSError:
            pass  # another download is using it


def delete_old_partials(output_dir):
    """Forget interrupted downloads that nobody resumed."""
    oldest = time.time() - PARTIAL_DAYS * 24 * 3600
    for folder in (output_dir, *(output_dir / name for name in FORMATS)):
        for partial in (folder / ".partial").glob("*"):
            if partial.stat().st_mtime < oldest:
                shutil.rmtree(partial, ignore_errors=True)


def choice_suffix(request):
    """Two versions of one video need two names, or yt-dlp takes the first file for the second."""
    choices = []
    if request.quality:
        choices.append(f"max {request.quality}p" if request.format == "video" else f"{request.quality} kbps")
    if request.codec:
        choices.append(f"prefer {request.codec}")
    return f" ({', '.join(choices)})" if choices else ""


def file_name(request, workspace):
    suffix = choice_suffix(request)
    if is_stream(request.url):
        prefix = "video" if request.format == "video" else "audio"
        return f"{prefix}_{workspace.started()}_{short_hash(request.url)[:4]}{suffix}.%(ext)s"
    if probe(request.url)["extractor"]:
        return f"%(uploader,channel,extractor)s - %(title).60s [%(id)s]{suffix}.%(ext)s"
    # On other sites the title and id can be just "video", so the link tells two videos apart.
    return f"%(title).60s [{short_hash(request.url)[:8]}]{suffix}.%(ext)s"


def literal_path(path):
    """yt-dlp expands %NAME% and $NAME in folder names. Doubling the sign keeps it as is."""
    return str(path).replace("%", "%%").replace("$", "$$")


def format_options(request):
    """What to download, and what to convert it to. `lang` goes first to keep the original language."""
    if request.format == "video":
        order = ["lang"]
        if request.quality:
            order.append(f"res:{request.quality}")
        if request.codec == "h264":
            order.append("acodec:aac")  # people choose H.264 to play the file anywhere, and that needs AAC too
        options = ["--merge-output-format", "mp4", "-S", ",".join(order)]
        if request.codec:
            # The ? accepts videos whose codec the site does not tell. Without a match, any codec is better than nothing.
            wanted = f"[vcodec~=?'{CODECS[request.codec]}']"
            options += ["-f", f"bv*{wanted}+ba/b{wanted}/bv*+ba/b"]
        return options
    if request.format == "original":
        return ["-x", "--audio-format", "best"]
    quality = f"{request.quality}K" if request.quality else "0"
    options = ["-x", "--audio-format", request.format, "--audio-quality", quality]
    if request.format in SAME_CODEC:
        options += ["-S", f"lang,acodec:{SAME_CODEC[request.format]}"]
    return options


def build_command(request, workspace, cookie_file=None):
    command = [
        sys.executable, "-m", "yt_dlp", "--ignore-config", "--encoding", "utf-8", "--color", "never",
        "--abort-on-unavailable-fragments",  # by default yt-dlp skips them and leaves a video with gaps
        "--newline", "--progress",
        "--progress-template",
        f"download:{MARK}progress %(progress.fragment_index)s %(progress.fragment_count)s "
        "%(progress.downloaded_bytes)s %(progress.total_bytes,progress.total_bytes_estimate)s",
        "--progress-template", f"postprocess:{MARK}post %(progress.postprocessor)s",
        "--print", f"before_dl:{MARK}title %(title)s",
        "--print", f"after_move:{MARK}file %(filepath)s",
        "-P", f"home:{literal_path(workspace.folder)}",
        "-P", f"temp:{literal_path(workspace.partial)}",
        "-o", file_name(request, workspace),
    ]
    command += format_options(request)
    command += ["--yes-playlist"] if request.all_videos else ["--no-playlist", "--playlist-items", "1"]
    for name, value in request.headers.items():
        command += ["--add-headers", f"{name}:{value}"]
    if cookie_file:
        command += ["--cookies", str(cookie_file)]
    return command + ["--", request.url]


def yt_dlp_environment():
    environment = {**os.environ, "PYTHONUTF8": "1"}
    # Some antivirus programs set this in browsers, and the helper inherits it from Chrome. Python
    # then tries to log its TLS keys to a file it cannot open, and every request fails.
    environment.pop("SSLKEYLOGFILE", None)
    return environment


def parse_percent(fields):
    """Percent from 'fragment_index fragment_count downloaded total', where any can be NA."""
    numbers = [float(f) if f.replace(".", "", 1).isdigit() else None for f in fields.split()]
    for done, total in (numbers[0:2], numbers[2:4]):
        if done is not None and total:
            return min(100, int(done * 100 / total))
    return None


class Download:
    def __init__(self, request, output_dir, session_folder, emit):
        self.request = request
        self._workspace = Workspace(request, output_dir)
        self._cookie_file = session_folder / f"cookies-{threading.get_ident()}-{id(self)}.txt"
        self._emit = emit
        self._lock = threading.Lock()
        self._process = None
        self._cancelled = False
        self.state = "starting"
        self.title = None
        self.percent = None
        self.error = None
        self.files = []

    def snapshot(self):
        return {
            "id": self.request.id, "url": self.request.url, "format": self.request.format,
            "quality": self.request.quality, "codec": self.request.codec,
            "state": self.state, "title": self.title, "percent": self.percent,
            "error": self.error, "files": [Path(f).name for f in self.files],
        }

    def _set(self, **changes):
        if any(getattr(self, name) != value for name, value in changes.items()):
            for name, value in changes.items():
                setattr(self, name, value)
            self._emit(self)

    def run(self):
        self._emit(self)
        error = None
        try:
            self._workspace.open()
            for cookies in cookie_attempts(self.request):
                error = self._attempt(cookies)
                if not error or self._cancelled:
                    break
        except OSError as e:
            error = str(e)
        if self._cancelled:
            self._set(state="cancelled")
        elif error:
            saved = f"{len(self.files)} saved, but not all: " if self.files else ""
            self._set(state="failed", error=saved + error)
        else:
            self._workspace.finish()
            self._set(state="done", percent=100)

    def cancel(self):
        with self._lock:
            self._cancelled = True
            if self._process and self._process.poll() is None:
                # /T also ends the ffmpeg that yt-dlp may have started
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(self._process.pid)],
                               capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)

    def _attempt(self, cookies):
        """Run yt-dlp once. Returns an error message, or None if it worked."""
        try:
            if cookies:
                self._cookie_file.write_text(netscape_cookies(cookies), encoding="utf-8")
            command = build_command(self.request, self._workspace, self._cookie_file if cookies else None)
            with self._lock:
                if self._cancelled:
                    return None
                self._process = subprocess.Popen(
                    command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    encoding="utf-8", errors="replace", cwd=Path(__file__).parent,
                    env=yt_dlp_environment(), creationflags=subprocess.CREATE_NO_WINDOW,
                )
            error = None
            for line in self._process.stdout:
                error = self._read_line(line.strip()) or error
            if self._process.wait() != 0:
                return error or "yt-dlp stopped without explaining why."
            return None if self.files else "No video was found on this page."
        finally:
            self._cookie_file.unlink(missing_ok=True)

    def _read_line(self, line):
        """Update the state from a line of yt-dlp. Returns the message if it is an error."""
        if line.startswith("ERROR:"):
            return line.removeprefix("ERROR:").strip()[:500]
        if not line.startswith(MARK):
            return None
        kind, _, value = line.removeprefix(MARK).partition(" ")
        if kind == "title":
            self._set(title=value)
        elif kind == "progress":
            self._set(state="downloading", percent=parse_percent(value))
        elif kind == "post" and value in CONVERTERS:
            self._set(state="converting", percent=None)
        elif kind == "file":
            self.files.append(value)
        return None


class Downloads:
    """Every download of this helper. `emit` receives a snapshot after each change."""

    def __init__(self, output_dir, emit):
        self._output_dir = output_dir
        self._emit = emit
        self._session = SessionFolder()
        delete_old_partials(output_dir)
        self._running = {}
        self._lock = threading.Lock()

    def start(self, request):
        """Start a download. Returns False if the same one is already running."""
        with self._lock:
            if any(d.request.key == request.key for d, _ in self._running.values()):
                return False
            download = Download(request, self._output_dir, self._session.path,
                                lambda d: self._emit(d.snapshot()))
            thread = threading.Thread(target=self._run, args=(download,))
            self._running[request.id] = (download, thread)
        thread.start()
        return True

    def _run(self, download):
        try:
            download.run()
        finally:
            with self._lock:
                del self._running[download.request.id]

    def cancel(self, download_id):
        with self._lock:
            download, _ = self._running.get(download_id, (None, None))
        if download:
            download.cancel()

    def close(self):
        """Cancel what is running, wait for it and delete the cookie folder."""
        with self._lock:
            running = list(self._running.values())
        for download, _ in running:
            download.cancel()
        for _, thread in running:
            thread.join()
        self._session.close()
