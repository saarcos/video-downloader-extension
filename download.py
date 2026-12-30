import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

DOWNLOADS_DIR = Path(__file__).with_name("downloads")
COOKIES_FILE = Path(__file__).with_name("cookies.txt")
# X session (optional): only needed for sensitive posts or private accounts
COOKIES_X_FILE = Path(__file__).with_name("cookies_x.txt")
X_DOMAINS = ("x.com", "twitter.com", "t.co")


def is_x(url):
    """True if the link is from X/Twitter, including subdomains such as www. or mobile."""
    if "://" not in url:
        url = "https://" + url
    host = (urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in X_DOMAINS)


def write_cookie_file(cookie, url):
    """Convert 'a=1; b=2' into a Netscape cookie file for yt-dlp."""
    u = urlparse(url)
    if is_x(url):
        # yt-dlp uses x.com and api.x.com even when the link is from twitter.com or t.co
        host, subdomains, secure = ".x.com", "TRUE", "TRUE"
    else:
        host, subdomains = u.hostname or "", "FALSE"
        secure = "TRUE" if u.scheme == "https" else "FALSE"
    expires = 2**31 - 1
    lines = ["# Netscape HTTP Cookie File"]
    cookie = cookie.strip()
    if cookie.lower().startswith("cookie:"):
        cookie = cookie[len("cookie:"):]
    for pair in cookie.replace("\n", ";").split(";"):
        if "=" not in pair:
            continue
        name, value = pair.strip().split("=", 1)
        lines.append(f"{host}\t{subdomains}\t/\t{secure}\t{expires}\t{name}\t{value}")
    fd, path = tempfile.mkstemp(suffix=".txt", prefix="cookies_")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


def is_netscape(text):
    """A cookies.txt exported from the browser has fields separated by tabs."""
    return "\t" in text or text.lstrip().startswith("# Netscape")


# Usage: python download.py [--mp3] [link]
args = [a for a in sys.argv[1:] if a != "--mp3"]
mp3_only = "--mp3" in sys.argv[1:]
if args:
    url = args[0]
else:
    url = input("Paste the link: ").strip()
    if not mp3_only:
        mp3_only = input("Video or mp3? [Enter = video, m = mp3]: ").strip().lower() in ("m", "mp3")

if mp3_only:
    cmd = ["yt-dlp", "-x", "--audio-format", "mp3", "--audio-quality", "0"]
    # Separate folder: yt-dlp deletes the source file after converting. In the same
    # folder that could be a video downloaded earlier.
    folder = DOWNLOADS_DIR / "mp3"
else:
    cmd = ["yt-dlp", "--merge-output-format", "mp4"]
    folder = DOWNLOADS_DIR
temp_cookies = None

# cookies.txt holds the session of another site: never send it to X
x_link = is_x(url)
cookies_file = COOKIES_X_FILE if x_link else COOKIES_FILE

has_cookies = False
if cookies_file.exists():
    text = cookies_file.read_text(encoding="utf-8-sig")
    if is_netscape(text):
        cmd += ["--cookies", str(cookies_file)]
        has_cookies = True
    else:
        # Cookie pasted as is: skip the instruction lines (#)
        cookie = "\n".join(
            l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")
        )
        if cookie:
            temp_cookies = write_cookie_file(cookie, url)
            cmd += ["--cookies", temp_cookies]
            has_cookies = True

if ".m3u8" in url:
    if not has_cookies:
        cookie = input("Paste the cookie (Request Headers -> Cookie): ").strip()
        if cookie:
            temp_cookies = write_cookie_file(cookie, url)
            cmd += ["--cookies", temp_cookies]
    prefix = "audio" if mp3_only else "video"
    name = f"{prefix}_{datetime.now():%Y%m%d_%H%M%S}.%(ext)s"
    cmd += ["--referer", ""]
else:
    name = "%(uploader)s - %(title).60s [%(id)s].%(ext)s"

cmd += ["-o", f"{folder}/{name}", url]
try:
    result = subprocess.run(cmd, check=False)
    if x_link and result.returncode != 0 and not has_cookies:
        print(
            f"\nX did not return the {'audio' if mp3_only else 'video'}. If the post is sensitive or "
            f"from a private account, paste your x.com cookie into {COOKIES_X_FILE.name} and try again."
        )
finally:
    if temp_cookies:
        os.remove(temp_cookies)
