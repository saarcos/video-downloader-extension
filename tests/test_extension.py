"""The extension in a real browser, talking to the real helper.

Playwright's browsers read their own registry keys, so the user's Chrome is not touched.
"""
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import streams_in
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "host"))
import install  # noqa: E402

TEST_BROWSER_KEYS = [
    r"Software\Chromium\NativeMessagingHosts",
    r"Software\Google\Chrome for Testing\NativeMessagingHosts",
]
SCREENSHOTS = os.environ.get("SCREENSHOTS_DIR")


@pytest.fixture
def helper_installed():
    manifest = install.write_files()
    for key in TEST_BROWSER_KEYS:
        install.register(manifest, key)
    yield
    for key in TEST_BROWSER_KEYS:
        install.unregister(key)


@pytest.fixture
def browser(tmp_path):
    temp = tmp_path / "temp"
    temp.mkdir()
    output = tmp_path / "out"
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            tmp_path / "profile", channel="chromium", headless=True, executable_path=os.environ.get("CHROMIUM_PATH"),
            args=[f"--disable-extensions-except={ROOT / 'extension'}", f"--load-extension={ROOT / 'extension'}"],
            env={**os.environ, "VIDEO_DOWNLOADER_DIR": str(output), "TEMP": str(temp), "TMP": str(temp)},
        )
        worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")

        def open_popup(page):
            page.bring_to_front()
            tab_id = worker.evaluate("async () => (await chrome.tabs.query({active: true}))[0].id")
            popup = context.new_page()
            popup.set_viewport_size({"width": 340, "height": 560})
            popup.goto(f"chrome-extension://{install.extension_id()}/popup.html?tab={tab_id}")
            return popup

        def cookie_files():
            return list(temp.rglob("cookies-*.txt"))

        yield SimpleNamespace(context=context, output=output, open_popup=open_popup, cookie_files=cookie_files)
        context.close()


def play(browser, url):
    page = browser.context.new_page()
    page.goto(url)
    page.wait_for_function("document.title === 'Playing'")
    return page


def screenshot(popup, name):
    if SCREENSHOTS:
        popup.screenshot(path=Path(SCREENSHOTS) / f"{name}.png")


def finish(popup, count=1, timeout=60_000):
    """Wait for the downloads to end well and return their file names, newest first."""
    ended = popup.locator("#download-list li:is([data-state=done], [data-state=failed])")
    ended.nth(count - 1).wait_for(timeout=timeout)
    errors = popup.locator("#download-list .error").all_text_contents()
    assert errors == []
    return popup.locator("#download-list .name").all_text_contents()


@pytest.mark.parametrize("player", ["watch", "watch-open"])
def test_downloads_the_stream_a_page_plays(helper_installed, browser, site, player):
    popup = browser.open_popup(play(browser, f"{site.url}/{player}"))
    popup.locator("#stream-list").get_by_role("button", name="Video").first.click()
    [name] = finish(popup)
    screenshot(popup, f"stream-{player}")
    assert streams_in(browser.output / name) == {("h264", "video"), ("aac", "audio")}
    assert browser.cookie_files() == []


def test_shows_a_master_playlist_once_with_its_resolution(helper_installed, browser, site):
    popup = browser.open_popup(play(browser, f"{site.url}/watch-open"))
    popup.get_by_text("120p").wait_for()
    assert popup.locator("#stream-list .name").all_text_contents() == ["master.m3u8"]
    popup.get_by_text("Choose what to download").wait_for()
    assert not popup.locator("#page-actions").is_visible()


def test_forgets_the_streams_of_the_previous_page(helper_installed, browser, site):
    page = play(browser, f"{site.url}/watch")
    page.goto(f"{site.url}/clip.mp4")
    popup = browser.open_popup(page)
    popup.get_by_text("No video recognized").wait_for()
    assert popup.locator("#stream-list li").count() == 0
    assert popup.locator("#page-actions").is_visible()


def test_closing_chrome_leaves_no_cookies_and_never_exposes_other_sites(helper_installed, browser, site):
    browser.context.add_cookies([{"name": "bank", "value": "private", "url": "https://bank.example"}])
    site.segment_delay = 1
    popup = browser.open_popup(play(browser, f"{site.url}/watch"))
    popup.locator("#stream-list").get_by_role("button", name="Video").first.click()
    popup.locator("[data-state=downloading]").wait_for(timeout=30_000)
    screenshot(popup, "downloading")
    [cookie_file] = browser.cookie_files()
    cookies = cookie_file.read_text()
    assert "letmein" in cookies
    assert "private" not in cookies

    browser.context.close()
    deadline = time.monotonic() + 15
    while browser.cookie_files() and time.monotonic() < deadline:
        time.sleep(0.2)
    assert browser.cookie_files() == []


def test_explains_how_to_install_a_missing_helper(browser, site):
    page = browser.context.new_page()
    page.goto(f"{site.url}/clip.mp4")
    popup = browser.open_popup(page)
    popup.get_by_text("install.bat").wait_for()
    screenshot(popup, "missing-helper")
    assert not popup.locator("#main").is_visible()


@pytest.mark.live
def test_x_post_as_video_and_mp3(helper_installed, browser):
    page = browser.context.new_page()
    # X does not serve pages to a test browser. Only the link matters here: yt-dlp downloads from the real site.
    page.route("**/*", lambda route: route.fulfill(content_type="text/html", body="<title>Captain America on X</title>"))
    page.goto("https://x.com/captainamerica/status/719944021058060289")
    popup = browser.open_popup(page)
    popup.locator("#page-actions").get_by_role("button", name="Video").click()
    [video] = finish(popup)
    popup.locator("#page-actions").get_by_role("button", name="MP3").click()
    [mp3, _] = finish(popup, count=2)
    screenshot(popup, "x-live")
    assert ("h264", "video") in streams_in(browser.output / video)
    assert streams_in(browser.output / "mp3" / mp3) == {("mp3", "audio")}
