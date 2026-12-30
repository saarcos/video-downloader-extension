"""Registers the helper so that Chrome can start it.

    python host/install.py              install or repair
    python host/install.py --uninstall  remove
"""
import base64
import hashlib
import importlib.util
import json
import shutil
import sys
import winreg
from pathlib import Path

HOST_NAME = "io.github.saarcos.video_downloader"
HOST_DIR = Path(__file__).resolve().parent
GENERATED = HOST_DIR / "generated"
EXTENSION_MANIFEST = HOST_DIR.parent / "extension" / "manifest.json"
CHROME_KEY = r"Software\Google\Chrome\NativeMessagingHosts"


def extension_id():
    """Chrome derives the id from the public key in the manifest: 32 letters from a to p."""
    key = json.loads(EXTENSION_MANIFEST.read_text(encoding="utf-8"))["key"]
    digest = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32]
    return "".join(chr(ord("a") + int(digit, 16)) for digit in digest)


def in_batch(path):
    """A batch file reads %NAME% as a variable. Doubling the sign keeps it as is."""
    return str(path).replace("%", "%%")


def write_files():
    """Write the launcher and the manifest that Chrome reads. Returns the manifest path."""
    GENERATED.mkdir(exist_ok=True)
    # Chrome may not have these programs in its PATH, so the launcher adds their folders.
    tools = {str(Path(found).parent) for tool in ("ffmpeg", "deno") if (found := shutil.which(tool))}
    path_line = f'set "PATH={in_batch(";".join(sorted(tools)))};%PATH%"\n' if tools else ""
    launcher = GENERATED / "run_host.bat"
    launcher.write_text(
        f'@echo off\nchcp 65001 >nul\n{path_line}"{in_batch(sys.executable)}" "{in_batch(HOST_DIR / "host.py")}"\n',
        encoding="utf-8")
    manifest = GENERATED / f"{HOST_NAME}.json"
    manifest.write_text(json.dumps({
        "name": HOST_NAME,
        "description": "Runs yt-dlp for the Video Downloader extension",
        "path": str(launcher),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{extension_id()}/"],
    }, indent=2), encoding="utf-8")
    return manifest


def register(manifest, browser_key=CHROME_KEY):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{browser_key}\{HOST_NAME}") as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(manifest))


def unregister(browser_key=CHROME_KEY):
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"{browser_key}\{HOST_NAME}")
    except FileNotFoundError:
        pass


def main():
    if "--uninstall" in sys.argv[1:]:
        unregister()
        shutil.rmtree(GENERATED, ignore_errors=True)
        print("Helper removed. Remove the extension from chrome://extensions.")
        return 0

    if not importlib.util.find_spec("yt_dlp"):
        print(f'yt-dlp is missing. Install it with:\n  "{sys.executable}" -m pip install -U "yt-dlp[default]"')
        return 1
    if not shutil.which("ffmpeg"):
        print("Warning: ffmpeg is missing. Mp3 and most videos need it:\n  winget install Gyan.FFmpeg")
    if not shutil.which("deno"):
        print("Warning: deno is missing. YouTube needs it:\n  winget install DenoLand.Deno")
    if not importlib.util.find_spec("yt_dlp_ejs"):
        print("Warning: yt-dlp-ejs is missing. Some YouTube formats may be missing without it:\n"
              f'  "{sys.executable}" -m pip install -U "yt-dlp[default]"')

    register(write_files())
    print("Helper installed.\n\nNow load the extension:\n"
          "  1. Open chrome://extensions\n"
          "  2. Turn on Developer mode\n"
          f"  3. Press Load unpacked and choose {EXTENSION_MANIFEST.parent}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
