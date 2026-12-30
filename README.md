# Video downloader

A Chrome extension that downloads the video you are watching, as video or MP3. It uses [yt-dlp](https://github.com/yt-dlp/yt-dlp), so it works on the sites yt-dlp supports, and on pages that play a `.m3u8` or `.mpd` stream without DRM.

You do not copy links or cookies. The extension reads the link of the tab and your session on that site when you press the button.

It needs Windows and Chrome 132 or later.

## Install

You need Python 3.11 or later. In a terminal, from the project folder:

```
winget install Gyan.FFmpeg DenoLand.Deno
python -m pip install -U -r requirements.txt
.\install.bat
```

FFmpeg converts and merges files. YouTube needs Deno.

Then load the extension:

1. Open `chrome://extensions`.
2. Turn on **Developer mode**.
3. Press **Load unpacked** and choose the `extension` folder.

If you move the project folder, run `install.bat` again and load the extension from its new place.

## Use

1. Open the page of the video, such as an X post. On other sites, play the video first.
2. Press the extension icon, then **Video** or **MP3**.

Files go to `downloads/` and `downloads/mp3/`. Set the `VIDEO_DOWNLOADER_DIR` environment variable to use another folder.

One click downloads one video. Tick **Download every video in this post or list** for galleries and playlists.

Closing Chrome cancels the active downloads. Pressing the button again resumes them. Unfinished files stay in a `.partial` folder for up to 7 days.

## How it works

```
extension/  →  native messaging  →  host/host.py  →  yt-dlp  →  downloads/
```

An extension cannot run programs. Chrome starts a small Python helper and exchanges messages with it, without opening a network port. [The decision record](docs/decisions/0001-architecture.md) explains the alternatives.

## Your cookies

Cookies give access to your accounts, so:

- The extension reads them only when you press a button, and only those of the site you download from.
- The helper writes them to a temporary file for yt-dlp and deletes it when the download ends. If the computer crashes, the next start deletes it.
- On YouTube, the first try does not use your session. It is used only if that try fails, because YouTube can limit accounts that download.
- `.gitignore` excludes cookie files, and git hooks look for cookies in every file and commit message, and block the commit or push. They also search for the exact values in your local cookie files. Turn the hooks on in each clone with `git config core.hooksPath .githooks`.

Chrome warns that the extension can read data on all websites. It needs that to find streams and read the session on any site.

## Command line

`download.py` works without the extension:

```
python download.py "https://x.com/user/status/123"
python download.py --mp3 "https://x.com/user/status/123"
```

It reads `cookies_x.txt` for X and `cookies.txt` for other sites, if they exist.

## Development

```
python -m pip install -r requirements-dev.txt
playwright install chromium
node --test tests/extension.test.js
python -m pytest            # local test site, no internet
python -m pytest -m live    # downloads a real X post
```

## Troubleshooting

- **"The helper is not running".** Run `install.bat`, then reopen the extension window.
- **A site stopped working.** Update yt-dlp with `python -m pip install -U -r requirements.txt`.
- **"No video recognized on this page".** Open the page of the video itself, not a feed. If the site is not supported, play the video and reopen the window.

Download only what you have the right to download.
