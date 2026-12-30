"""download.py, copied to a temporary folder so that it never reads the real cookie files."""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


@pytest.fixture
def cli(tmp_path):
    (tmp_path / "host").mkdir()
    (tmp_path / "temp").mkdir()
    shutil.copy(ROOT / "download.py", tmp_path)
    shutil.copy(ROOT / "host" / "session.py", tmp_path / "host")
    (tmp_path / "cookies.txt").write_text("# help\nsession=letmein\n")

    def start(*args):
        return subprocess.Popen(
            [sys.executable, "download.py", *args], cwd=tmp_path, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env={**os.environ, "TEMP": str(tmp_path / "temp"), "TMP": str(tmp_path / "temp")})
    return start


def wait_until(condition, timeout=20):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.1)


def cookie_files(folder):
    return list((folder / "temp").rglob("cookies*"))


def test_downloads_with_the_pasted_cookie_and_deletes_it(cli, site, tmp_path):
    assert cli("--mp3", f"{site.url}/open/master.m3u8").wait(40) == 0
    assert len(list((tmp_path / "downloads" / "mp3").glob("audio_*.mp3"))) == 1
    assert cookie_files(tmp_path) == []


def test_the_next_run_deletes_cookies_left_by_a_crash(cli, site, tmp_path):
    site.segment_delay = 1
    crashed = cli(f"{site.url}/open/master.m3u8")
    wait_until(lambda: any(r.endswith(".ts") for r in site.requests))
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(crashed.pid)], capture_output=True, check=True)
    crashed.wait(10)
    assert cookie_files(tmp_path)
    site.segment_delay = 0
    cli(f"{site.url}/clip.mp4").wait(40)
    assert cookie_files(tmp_path) == []
