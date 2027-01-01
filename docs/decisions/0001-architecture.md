# 0001. Chrome extension with a local helper

Status: accepted. Date: 2026-12-30.

## Problem

Downloading a video means copying its link, pasting it into `download.py` and copying the cookies of each site by hand.
The flow that must work well is to open a video in Chrome, press a button and get the file in `downloads/`.

## Forces

- **Platforms.** Everything yt-dlp supports, and yt-dlp is written in Python. This is the strongest force.
- **Sensitive data.** Cookies give access to the user's accounts. They must not reach the repository, a log or another website.
- **Use.** One person, one Windows PC with Chrome. No server and no cost.
- **What exists.** `download.py`, yt-dlp, ffmpeg and Python are already installed.

## Options

### A. Extension only (the simplest)

```
extension/   detects, downloads and converts
```

The extension downloads with Chrome's own functions.
It installs in one step. But an extension cannot run Python, so the extraction for every platform would have to be rewritten and maintained.

### B. Extension and local helper (chosen)

```
extension/   button, .m3u8 and .mpd detection, cookie reading
host/        Python program that runs yt-dlp, and its installer
tests/
download.py  still works on its own
```

1. The user chooses a format and a quality, and presses Download.
2. The extension reads the cookies of that site and sends them to the helper with the link.
3. Chrome starts the helper and talks to it through native messaging, without opening a network port.
4. The helper runs yt-dlp and reports the progress.

Updating yt-dlp is enough to follow the changes of each platform.
The cost is installing two parts. Leaving this design is cheap, because the helper does not depend on the interface.

### Also rejected

A local server that is always running. The user has to start it, and it needs protection from other web pages.

## Data

- **Download.** Link, format, quality limit, preferred video codec and state. `extension/formats.json` and `extension/codecs.json` list the choices, and both parts read them. Only the helper changes the state. The extension displays it.
- **States.** `starting`, `downloading`, `converting`, and a final one, which is `done`, `failed` or `cancelled`.
- **Detected stream.** A `.m3u8` or `.mpd` link seen in a tab, with the headers Chrome sent. It belongs to one page, and is deleted when the tab closes.

## Edges

| System | If it fails | If it repeats |
| --- | --- | --- |
| Local helper | The extension explains how to install it | The installer can run any number of times |
| yt-dlp | The extension shows its error | A second click on an active download does nothing |
| ffmpeg | The installer warns when it is missing | Does not apply |
| Cookies | They go to a temporary file that is deleted at the end | The next start deletes what a crash left behind |
| Chrome closes | Active downloads are cancelled | Pressing the button again resumes what yt-dlp can resume |

## Decisions the user can notice

1. **Permission on every site.** Chrome warns that the extension can read data on all websites. Detecting streams and reading cookies on any platform requires it. Asking site by site is stricter, but adds a step on every new site.
2. **Cookies are read only when the button is pressed,** and only those of the site of the video.
3. **YouTube is tried without cookies first.** If that fails, it retries with them. Downloading with an account can lead YouTube to limit it.
4. **One click downloads one video.** A checkbox downloads every video of a post or list. Without this limit, a click on the YouTube home page would try to download every recommendation.
5. **The quality is a limit, not a list of what the video has.** yt-dlp takes the best quality within the limit, or the closest one above it if there is none. Listing the real qualities takes several seconds per page, and needs the cookies before the user presses the button.
6. **No DRM.** Netflix, Disney+ and similar sites are out of scope. yt-dlp does not support them.

## Done means

1. A public X post downloads as video and as mp3 from the button, without copying anything.
2. The session cookies reach yt-dlp, and no cookie file remains at the end.
3. A `.m3u8` that plays on a page appears in the extension and downloads.
4. Without the helper, the extension says what to do.
5. The repository contains no cookies or videos, and the tests pass in GitHub Actions.

## When to reconsider

- If people who cannot install Python will use it. The helper would need to become an `.exe`.
- If Chrome stops allowing extensions loaded in developer mode.
