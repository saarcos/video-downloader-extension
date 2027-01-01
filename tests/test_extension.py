"""The extension in a real browser, talking to the real helper.

Playwright's browsers read their own registry keys, so the user's Chrome is not touched.
"""
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import height_of, streams_in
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
def helper_missing(tmp_path):
    # Test browsers fall back to the helper installed in the user's Chrome, so point them to a file that is not there.
    for key in TEST_BROWSER_KEYS:
        install.register(tmp_path / "missing.json", key)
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
            ignore_default_args=["--disable-back-forward-cache"],
            env={**os.environ, "VIDEO_DOWNLOADER_DIR": str(output), "TEMP": str(temp), "TMP": str(temp)},
        )
        worker = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
        # Playwright reports the worker before its code runs. A page opened too early would play unseen.
        worker.evaluate("""async () => {
          while (!globalThis.chrome?.webRequest?.onSendHeaders.hasListeners()) await new Promise((r) => setTimeout(r, 20));
          await chrome.tabs.query({}); // by the time Chrome answers this, it has registered the listeners too
        }""")

        def open_popup(page):
            page.bring_to_front()
            tab_id = worker.evaluate("async () => (await chrome.tabs.query({active: true}))[0].id")
            popup = context.new_page()
            popup.set_viewport_size({"width": 360, "height": 560})
            popup.goto(f"chrome-extension://{install.extension_id()}/popup.html?tab={tab_id}")
            return popup

        def cookie_files():
            return list(temp.rglob("cookies-*.txt"))

        yield SimpleNamespace(context=context, output=output, open_popup=open_popup, cookie_files=cookie_files, worker=worker)
        context.close()


def play(browser, url):
    page = browser.context.new_page()
    page.goto(url)
    page.wait_for_function("document.title === 'Playing'")
    return page


def chosen_limit(popup):
    return popup.locator("#limit-stops .on").text_content()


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
    popup.locator("#stream-list").get_by_role("button", name="Download").first.click()
    [name] = finish(popup)
    screenshot(popup, f"stream-{player}")
    assert streams_in(browser.output / name) == {("h264", "video"), ("aac", "audio")}
    assert browser.cookie_files() == []


def test_shows_a_master_playlist_once_with_its_resolution(helper_installed, browser, site):
    popup = browser.open_popup(play(browser, f"{site.url}/watch-open"))
    popup.get_by_text("120p").wait_for()
    assert popup.locator("#stream-list .name").all_text_contents() == ["master.m3u8"]
    popup.get_by_text("Choose the quality").wait_for()
    assert not popup.locator("#download").is_visible()


def test_downloads_the_chosen_quality_and_remembers_it(helper_installed, browser, site):
    page = browser.context.new_page()
    page.goto(f"{site.url}/watch-qualities")
    page.wait_for_function("document.title === 'Playing'")
    popup = browser.open_popup(page)
    popup.locator("#limit-stops").get_by_text("480p").click()
    popup.get_by_role("slider", name="Quality").press("ArrowLeft")
    popup.get_by_label("Video codec").select_option("H.264")
    screenshot(popup, "quality-video")
    popup.locator("#stream-list").get_by_role("button", name="Download").click()
    [name] = finish(popup)
    assert height_of(browser.output / name) == 360

    popup.get_by_text("Audio", exact=True).click()
    popup.locator("#limit-stops").get_by_text("192").click()
    popup.locator("#download-list").get_by_text("Done, video, up to 360p, H.264").wait_for()
    popup.close()

    popup = browser.open_popup(page)
    assert chosen_limit(popup) == "192"
    popup.locator("#stream-list").get_by_role("button", name="Download").click()
    [audio] = finish(popup)
    screenshot(popup, "quality-audio")
    assert streams_in(browser.output / "mp3" / audio) == {("mp3", "audio")}
    popup.get_by_text("Video", exact=True).click()
    assert chosen_limit(popup) == "360p"
    assert popup.get_by_label("Video codec").input_value() == "h264"


def test_shows_the_video_on_screen_and_the_logo_of_the_site(helper_installed, browser, site):
    page = browser.context.new_page()
    page.goto(f"{site.url}/clip-page")
    page.wait_for_function("document.querySelector('video').currentTime > 0.2")
    popup = browser.open_popup(page)
    popup.locator("#picture img").wait_for()
    assert popup.locator("#picture img").get_attribute("src").startswith("data:image/jpeg")
    popup.locator("#site-logo").wait_for()
    assert popup.locator("#site-logo").get_attribute("src") == f"{site.url}/logo.svg"


def test_shows_the_picture_of_the_page_if_there_is_no_video_on_screen(helper_installed, browser, site):
    page = browser.context.new_page()
    page.goto(f"{site.url}/shared-page")
    popup = browser.open_popup(page)
    popup.locator("#picture img").wait_for()
    assert popup.locator("#picture img").get_attribute("src") == f"{site.url}/shared.svg"


def test_a_page_without_a_picture_has_no_empty_space_for_it(helper_installed, browser, site):
    popup = browser.open_popup(play(browser, f"{site.url}/watch"))
    popup.locator("#stream-list li").first.wait_for()
    assert not popup.locator("#picture").is_visible()


def test_the_button_shows_its_download_and_can_cancel_it(helper_installed, browser, site):
    page = browser.context.new_page()
    # The link of a stream opened as a page, slow enough to see it advance
    page.route("**/open/low.m3u8", lambda route: route.fulfill(content_type="text/html", body="<title>Slow</title>"))
    browser.context.add_cookies([{"name": "session", "value": "letmein", "url": site.url}])
    page.goto(f"{site.url}/open/low.m3u8")
    site.segment_delay = 0.5
    popup = browser.open_popup(page)
    popup.locator("#download:enabled").click()
    popup.locator("#download:disabled", has_text="Downloading").wait_for()
    assert popup.locator("#download-list li").count() == 0
    popup.locator("#cancel").click()
    popup.locator("[data-state=cancelled]").wait_for()
    assert popup.locator("#download").is_enabled()


def test_a_new_popup_shows_running_downloads_but_not_finished_ones(helper_installed, browser, site):
    page = play(browser, f"{site.url}/watch")
    popup = browser.open_popup(page)
    popup.locator("#stream-list").get_by_role("button", name="Download").first.click()
    finish(popup)
    site.segment_delay = 0.5
    popup.get_by_text("Audio", exact=True).click()
    popup.locator("#stream-list").get_by_role("button", name="Download").first.click()
    popup.locator("[data-state=downloading]").wait_for()
    popup.close()

    popup = browser.open_popup(page)
    popup.locator("[data-state=downloading]").wait_for()
    assert popup.locator("#download-list li").count() == 1
    finish(popup)
    popup.close()
    popup = browser.open_popup(page)
    popup.locator("#stream-list li").first.wait_for()
    assert popup.locator("#download-list li").count() == 0


def test_an_error_with_the_popup_closed_is_shown_once(helper_installed, browser, site):
    page = play(browser, f"{site.url}/watch")
    popup = browser.open_popup(page)
    site.segment_delay = 0.5
    popup.locator("#stream-list").get_by_role("button", name="Download").first.click()
    popup.locator("[data-state=downloading]").wait_for()
    popup.close()
    site.broken = True
    browser.worker.evaluate("""async () => {
      while ((await chrome.storage.session.get("downloads")).downloads[0]?.state !== "failed")
        await new Promise((r) => setTimeout(r, 200));
    }""")

    popup = browser.open_popup(page)
    popup.locator("[data-state=failed]").wait_for()
    popup.close()
    popup = browser.open_popup(page)
    popup.locator("#stream-list li").first.wait_for()
    assert popup.locator("#download-list li").count() == 0


def test_forgets_the_streams_of_the_previous_page(helper_installed, browser, site):
    page = play(browser, f"{site.url}/watch")
    page.goto(f"{site.url}/clip.mp4")
    popup = browser.open_popup(page)
    popup.get_by_text("No video recognized").wait_for()
    assert popup.locator("#stream-list li").count() == 0
    assert popup.locator("#download").is_visible()


def test_going_back_shows_the_streams_of_that_page(helper_installed, browser, site):
    page = play(browser, f"{site.url}/watch-open")
    page.goto(f"{site.url}/clip.mp4")
    page.evaluate("setTimeout(() => history.back(), 50)")
    page.wait_for_function("document.title === 'Playing'")
    popup = browser.open_popup(page)
    popup.get_by_text("120p").wait_for()


def test_downloading_a_file_from_the_page_keeps_its_streams(helper_installed, browser, site):
    page = play(browser, f"{site.url}/watch-open")
    with page.expect_download():
        page.evaluate("location.href = '/file'")
    popup = browser.open_popup(page)
    popup.get_by_text("120p").wait_for()


def test_sends_every_cookie_of_the_site_and_none_of_the_others(browser, site):
    # Chrome accepts Secure cookies over http only from localhost
    page = play(browser, f"{site.url}/watch-open".replace("127.0.0.1", "localhost"))
    browser.worker.evaluate("""() => {
      globalThis.sent = [];
      const event = { addListener() {} };
      chrome.runtime.connectNative = () => ({
        postMessage: (m) => sent.push(m), onMessage: event, onDisconnect: event, disconnect() {},
      });
    }""")
    browser.context.add_cookies([{"name": "bank", "value": "private", "url": "https://bank.example"}])
    popup = browser.open_popup(page)
    popup.locator("#streams-summary").click()  # the simulated helper does not say that the site is unsupported
    popup.locator("#stream-list").get_by_role("button", name="Download").first.click()
    popup.wait_for_timeout(500)
    [request] = browser.worker.evaluate("sent.filter((m) => m.type === 'start')")
    assert {c["name"]: c["value"] for c in request["cookies"]} == {
        "session": "letmein", "embedded": "partitioned-value"}


def test_downloads_from_a_sandboxed_page(helper_installed, browser, site):
    page = browser.context.new_page()
    # Chrome has no cookie partition for these pages and answers with an error
    page.route("**/clip.mp4", lambda route: route.fulfill(
        content_type="text/html", body="<title>Sandboxed</title>", headers={"Content-Security-Policy": "sandbox"}))
    page.goto(f"{site.url}/clip.mp4")
    popup = browser.open_popup(page)
    popup.locator("#download").click()
    assert len(finish(popup, timeout=20_000)) == 1


def test_closing_chrome_cancels_and_leaves_no_cookies(helper_installed, browser, site):
    site.segment_delay = 1
    popup = browser.open_popup(play(browser, f"{site.url}/watch"))
    popup.locator("#stream-list").get_by_role("button", name="Download").first.click()
    popup.locator("[data-state=downloading]").wait_for(timeout=30_000)
    screenshot(popup, "downloading")
    assert len(browser.cookie_files()) == 1

    browser.context.close()
    deadline = time.monotonic() + 15
    while browser.cookie_files() and time.monotonic() < deadline:
        time.sleep(0.2)
    assert browser.cookie_files() == []


def test_explains_how_to_install_a_missing_helper(helper_missing, browser, site):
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
    popup.locator("#limit-stops").get_by_text("360p").click()
    popup.get_by_role("button", name="Download video, up to 360p").click()
    [video] = finish(popup)
    popup.get_by_role("radio", name="Audio").check(force=True)
    popup.get_by_role("button", name="Download MP3").click()
    [mp3, _] = finish(popup, count=2)
    screenshot(popup, "x-live")
    assert ("h264", "video") in streams_in(browser.output / video)
    assert height_of(browser.output / video) == 360
    assert streams_in(browser.output / "mp3" / mp3) == {("mp3", "audio")}
