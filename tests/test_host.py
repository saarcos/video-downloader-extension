"""Talks to host.py the way Chrome does: messages over stdin and stdout, with the real yt-dlp."""
import json
import os
import queue
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from conftest import height_of, kbps_of, seconds_in, streams_in

HOST = Path(__file__).parents[1] / "host" / "host.py"
FINAL = ("done", "failed", "cancelled")


class Helper:
    def __init__(self, folder, **environment):
        self.output = folder / "out"
        self.temp = folder / "temp"
        self.temp.mkdir(exist_ok=True)
        env = {**os.environ, "VIDEO_DOWNLOADER_DIR": str(self.output), "TEMP": str(self.temp), "TMP": str(self.temp),
               **environment}
        self.process = subprocess.Popen([sys.executable, HOST], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
        self.messages = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        while header := self.process.stdout.read(4):
            self.messages.put(json.loads(self.process.stdout.read(struct.unpack("=I", header)[0])))

    def send(self, **message):
        data = json.dumps(message).encode()
        self.process.stdin.write(struct.pack("=I", len(data)) + data)
        self.process.stdin.flush()

    def wait_for(self, condition, timeout=40):
        deadline = time.monotonic() + timeout
        while True:
            message = self.messages.get(timeout=max(0.1, deadline - time.monotonic()))
            if condition(message):
                return message

    def result(self, download_id):
        return self.wait_for(lambda m: m.get("download", {}).get("id") == download_id
                             and m["download"]["state"] in FINAL)["download"]

    def cookie_files(self):
        return list(self.temp.rglob("cookies*"))

    def close(self):
        self.process.stdin.close()
        self.process.wait(20)


@pytest.fixture
def helper(tmp_path):
    helper = Helper(tmp_path)
    yield helper
    if helper.process.poll() is None:
        helper.close()


def stream_request(site, **changes):
    return {"type": "start", "id": "one", "url": f"{site.url}/hls/master.m3u8", "format": "video",
            "headers": {"Referer": f"{site.url}/watch"},
            "cookies": [{"domain": "127.0.0.1", "hostOnly": True, "path": "/", "name": "session", "value": "letmein"}],
            **changes}


@pytest.mark.parametrize("format, folder, streams", [
    ("video", ".", {("h264", "video"), ("aac", "audio")}),
    ("mp3", "mp3", {("mp3", "audio")}),
    ("m4a", "m4a", {("aac", "audio")}),
    ("opus", "opus", {("opus", "audio")}),
    ("flac", "flac", {("flac", "audio")}),
    ("wav", "wav", {("pcm_s16le", "audio")}),
    ("original", "original", {("aac", "audio")}),
])
def test_downloads_a_stream_that_needs_the_session(helper, site, format, folder, streams):
    helper.send(**stream_request(site, format=format))
    result = helper.result("one")
    assert (result["state"], result["error"]) == ("done", None)
    assert streams_in(helper.output / folder / result["files"][0]) == streams
    assert helper.cookie_files() == []


@pytest.mark.parametrize("quality, height", [(None, 720), (720, 720), (480, 360), (360, 360)])
def test_downloads_the_best_video_within_the_limit(helper, site, quality, height):
    helper.send(type="start", id="one", url=f"{site.url}/qualities/master.m3u8", format="video", quality=quality)
    result = helper.result("one")
    assert (result["error"], result["quality"]) == (None, quality)
    assert height_of(helper.output / result["files"][0]) == height


@pytest.mark.parametrize("codec, name", [(None, "hevc"), ("h264", "h264"), ("h265", "hevc"), ("av1", "hevc")])
def test_downloads_the_chosen_codec_or_another_if_there_is_none(helper, site, codec, name):
    helper.send(type="start", id="one", url=f"{site.url}/codecs/master.m3u8", format="video", codec=codec)
    result = helper.result("one")
    assert (result["error"], result["codec"]) == (None, codec)
    assert streams_in(helper.output / result["files"][0]) == {(name, "video"), ("aac", "audio")}


def test_a_codec_works_when_the_site_does_not_tell_which_one_it_uses(helper, site):
    helper.send(type="start", id="one", url=f"{site.url}/clip.mp4", format="video", codec="h264", quality=720)
    result = helper.result("one")
    assert (result["state"], result["error"]) == ("done", None)


def test_mp3_has_the_chosen_bitrate(helper, site):
    helper.send(type="start", id="one", url=f"{site.url}/ep2/video.mp4", format="mp3", quality=128)
    [name] = helper.result("one")["files"]
    assert kbps_of(helper.output / "mp3" / name) == pytest.approx(128, abs=5)


def test_two_qualities_of_one_file_are_both_kept(helper, site):
    names = set()
    for quality in (320, 128):
        helper.send(type="start", id=str(quality), url=f"{site.url}/clip.mp4", format="mp3", quality=quality)
        names.update(helper.result(str(quality))["files"])
    assert {p.name for p in (helper.output / "mp3").glob("*.mp3")} == names
    assert len(names) == 2


@pytest.mark.parametrize("choice", [
    {"format": "exe"}, {"format": "video", "quality": 1081}, {"format": "video", "quality": "720,ext"},
    {"format": "flac", "quality": 320}, {"format": "video", "codec": "h264']/b"}, {"format": "mp3", "codec": "h264"}])
def test_rejects_a_quality_that_is_not_offered(helper, site, choice):
    helper.send(type="start", id="bad", url=f"{site.url}/clip.mp4", **choice)
    assert helper.wait_for(lambda m: m["type"] == "rejected")["id"] == "bad"


@pytest.mark.parametrize("missing", ["cookies", "headers"])
def test_reports_the_error_when_the_site_refuses(helper, site, missing):
    helper.send(**stream_request(site, **{missing: None}))
    result = helper.result("one")
    assert result["state"] == "failed"
    assert "403" in result["error"]


def test_works_when_an_antivirus_sets_a_key_log_for_the_browser(tmp_path, site):
    helper = Helper(tmp_path, SSLKEYLOGFILE=str(tmp_path / "missing" / "keys.log"))
    helper.send(**stream_request(site))
    assert helper.result("one")["error"] is None
    helper.close()


def test_mp3_keeps_a_video_downloaded_before(helper, site):
    helper.send(type="start", id="v", url=f"{site.url}/clip.mp4", format="video")
    video = helper.output / helper.result("v")["files"][0]
    helper.send(type="start", id="a", url=f"{site.url}/clip.mp4", format="mp3")
    assert helper.result("a")["state"] == "done"
    assert video.exists()


def test_downloading_again_is_done_too(helper, site):
    for download_id in ("first", "second"):
        helper.send(type="start", id=download_id, url=f"{site.url}/clip.mp4", format="mp3")
        result = helper.result(download_id)
        assert (result["state"], len(result["files"])) == ("done", 1)


@pytest.mark.parametrize("format, folder", [("video", "."), ("mp3", "mp3")])
def test_two_videos_with_the_same_name_are_both_kept(helper, site, format, folder):
    for episode in ("ep1", "ep2"):
        helper.send(type="start", id=episode, url=f"{site.url}/{episode}/video.mp4", format=format)
    finished = [helper.wait_for(lambda m: m.get("download", {}).get("state") in FINAL)["download"] for _ in range(2)]
    seconds = {d["id"]: seconds_in(helper.output / folder / d["files"][0]) for d in finished}
    assert seconds == {"ep1": pytest.approx(2, abs=0.2), "ep2": pytest.approx(5, abs=0.2)}


def test_a_conversion_that_was_cancelled_is_done_again(helper, site, media):
    request = {"type": "start", "url": f"{site.url}/long.mp4", "format": "mp3"}
    helper.send(id="first", **request)
    helper.wait_for(lambda m: m.get("download", {}).get("state") == "converting")
    time.sleep(0.7)  # let ffmpeg write part of the mp3
    helper.send(type="cancel", id="first")
    assert helper.result("first")["state"] == "cancelled"
    assert not list((helper.output / "mp3").glob("*.mp3"))

    helper.send(id="second", **request)
    [name] = helper.result("second")["files"]
    assert seconds_in(helper.output / "mp3" / name) == pytest.approx(seconds_in(media / "long.mp4"), abs=5)


def test_a_cancelled_stream_is_resumed_and_leaves_nothing_behind(helper, site):
    site.segment_delay = 0.4
    helper.send(**stream_request(site))
    helper.wait_for(lambda m: (m.get("download", {}).get("percent") or 0) >= 50)
    helper.send(type="cancel", id="one")
    helper.result("one")
    site.requests.clear()
    helper.send(**stream_request(site, id="two"))
    [name] = helper.result("two")["files"]
    assert len([r for r in site.requests if r.endswith(".ts")]) < 8
    assert seconds_in(helper.output / name) == pytest.approx(8, abs=0.3)
    assert [p.name for p in helper.output.iterdir()] == [name]


def test_the_output_folder_can_contain_variable_signs(tmp_path, site):
    folder = tmp_path / "100% $USERNAME"
    folder.mkdir()
    helper = Helper(folder)
    helper.send(type="start", id="one", url=f"{site.url}/clip.mp4", format="video")
    [name] = helper.result("one")["files"]
    assert (helper.output / name).exists()
    helper.close()


def test_cancel_stops_a_running_download(helper, site):
    site.segment_delay = 1
    helper.send(**stream_request(site))
    helper.wait_for(lambda m: m.get("download", {}).get("state") == "downloading")
    helper.send(type="cancel", id="one")
    assert helper.result("one")["state"] == "cancelled"
    assert helper.cookie_files() == []


def test_a_second_click_does_not_download_twice(helper, site):
    site.segment_delay = 0.3
    helper.send(**stream_request(site))
    helper.send(**stream_request(site, id="two"))
    assert helper.wait_for(lambda m: m["type"] == "rejected")["id"] == "two"
    assert helper.result("one")["state"] == "done"


def test_closing_chrome_cancels_and_deletes_the_cookies(helper, site):
    site.segment_delay = 1
    helper.send(**stream_request(site))
    helper.wait_for(lambda m: m.get("download", {}).get("state") == "downloading")
    assert helper.cookie_files()
    helper.close()
    assert [p for p in helper.temp.rglob("*") if p.is_file()] == []


def test_the_next_start_deletes_cookies_left_by_a_crash(tmp_path, site):
    crashed = Helper(tmp_path)
    site.segment_delay = 1
    crashed.send(**stream_request(site))
    crashed.wait_for(lambda m: m.get("download", {}).get("state") == "downloading")
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(crashed.process.pid)], capture_output=True, check=True)
    assert crashed.cookie_files()
    crashed.process.wait(10)

    running = Helper(tmp_path)
    running.send(**stream_request(site, id="alive"))
    running.wait_for(lambda m: m.get("download", {}).get("state") == "downloading")
    assert len(running.cookie_files()) == 1

    # A third helper, as in a second Chrome profile, must respect the one that is running.
    third = Helper(tmp_path)
    third.send(type="probe", url="https://example.com")
    third.wait_for(lambda m: m["type"] == "probe")
    assert len(running.cookie_files()) == 1
    third.close()
    running.close()


@pytest.mark.parametrize("url", ["file:///C:/Windows/win.ini", "--exec=calc", "javascript:alert(1)"])
def test_rejects_links_that_are_not_web_pages(helper, url):
    helper.send(type="start", id="bad", url=url, format="video")
    assert helper.wait_for(lambda m: m["type"] == "rejected")["id"] == "bad"


@pytest.mark.parametrize("url, extractor, kind", [
    ("https://x.com/someone/status/1732824684683784516", "twitter", "video"),
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube", "video"),
    ("https://www.youtube.com/", "youtube:recommended", "list"),
    ("https://x.com/home", None, "unknown"),
    ("https://www.disneyplus.com/video/abc", None, "refused"),
])
def test_probe_says_who_handles_a_page(helper, url, extractor, kind):
    helper.send(type="probe", url=url)
    message = helper.wait_for(lambda m: m["type"] == "probe")
    assert (message["extractor"], message["kind"]) == (extractor, kind)
