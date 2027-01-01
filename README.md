<img src="extension/icons/logo.svg" alt="" width="72">

# Video downloader

A Chrome extension that downloads the video you are watching, as video or audio, in the quality you choose. It uses [yt-dlp](https://github.com/yt-dlp/yt-dlp), so it works on the sites yt-dlp supports, and on pages that play a `.m3u8` or `.mpd` stream without DRM.

You do not copy links or cookies. The extension reads the link of the tab and your session on that site when you press the button.

It needs Windows and Chrome 132 or later.

## Install

There are two parts: a Python program that downloads the videos, called the helper, and the extension that tells it what to download.

### 1. Install the programs it needs

Open PowerShell and run:

```powershell
winget install Python.Python.3.13
winget install Gyan.FFmpeg
winget install DenoLand.Deno
```

| Program | What it does |
| --- | --- |
| Python 3.11 or later | Runs the helper and yt-dlp |
| FFmpeg | Joins video and sound, and converts audio |
| Deno | YouTube needs it |

Close PowerShell and open it again, so that it finds the new programs. Check them:

```powershell
python --version
ffmpeg -version
deno --version
```

If `python` opens the Microsoft Store, turn off `python.exe` in **Settings > Apps > Advanced app settings > App execution aliases**.

### 2. Install the helper

In PowerShell, go to the project folder and run:

```powershell
python -m pip install -U -r requirements.txt
.\install.bat
```

The first command installs yt-dlp. The second tells Chrome where the helper is, and warns you if a program is missing. You do not have to start the helper: Chrome does it.

### 3. Load the extension

1. Open `chrome://extensions`.
2. Turn on **Developer mode**.
3. Press **Load unpacked** and choose the `extension` folder.

### Update, move or remove

- **Update yt-dlp.** Run `python -m pip install -U -r requirements.txt`. Do this when a site stops working.
- **Update the project.** Press the reload button of the extension in `chrome://extensions`.
- **Move the folder.** Run `install.bat` again and load the extension from its new place.
- **Remove.** Run `.\install.bat --uninstall`, then remove the extension from `chrome://extensions`.

## Use

1. Open the page of the video, such as an X post. On other sites, play the video first.
2. Press the extension icon.
3. Choose **Video** or **Audio**, drag the bar to the quality you want, then press **Download**. The extension remembers your choice.

| Type | Choices |
| --- | --- |
| Video (MP4) | Best, or up to 4K, 1440p, 1080p, 720p, 480p or 360p |
| MP3 | Best, 320, 256, 192 or 128 kbps |
| M4A, Opus | Kept without conversion when the site already uses that codec |
| FLAC, WAV | Larger files. They cannot sound better than the site's audio |
| Original | The site's own audio, without conversion when possible |

For video you can also choose the codec, which is how the video is compressed:

| Codec | When to choose it |
| --- | --- |
| Any | You want the best quality |
| H.264 | The file must play on every device. YouTube has it only up to 1080p |
| H.265 | You want a smaller file. Few sites have it |
| VP9 | You want a smaller file. Common on YouTube |
| AV1 | You want the smallest file, and your device is recent |

The extension does not convert the video. If it does not have that codec, you get another one. The codec goes before the quality: H.264 with 4K gives 1080p on YouTube.

The video quality is a limit. If the video does not have 1080p, you get the best one below it. If every quality is above the limit, you get the closest one.

Videos go to `downloads/`, and each audio format to its own folder, such as `downloads/mp3/`. Set the `VIDEO_DOWNLOADER_DIR` environment variable to use another folder.

One click downloads one video. Tick **Download every video in this post or list** for galleries and playlists.

Closing Chrome cancels the active downloads. Pressing the button again resumes them. Unfinished files stay in a `.partial` folder for up to 7 days.

## How it works

```mermaid
sequenceDiagram
    actor You
    participant E as Extension<br>(Chrome)
    participant H as Helper<br>(host/host.py)
    participant Y as yt-dlp and FFmpeg
    participant S as Video site

    You->>E: Open the extension on a video page
    E->>H: Start it and ask: is this site supported?
    H-->>E: Yes, no, or it is a list
    You->>E: Choose the quality and press Download
    E->>E: Read the cookies of that site
    E->>H: Link, format, quality and cookies
    H->>Y: Run yt-dlp with those options
    Y->>S: Ask for the video
    S-->>Y: Video and sound
    Y-->>H: Progress
    H-->>E: Progress
    Y->>Y: Join or convert the file
    Y-->>H: File saved in downloads/
    H->>H: Delete the temporary cookies
    H-->>E: Done
```

An extension cannot run programs. Chrome starts a small Python helper and exchanges messages with it, without opening a network port. [The decision record](docs/decisions/0001-architecture.md) explains the alternatives.

## Your cookies

Cookies give access to your accounts, so:

- The extension reads them only when you press a button, and only those of the site you download from.
- The helper writes them to a temporary file for yt-dlp and deletes it when the download ends. If the computer crashes, the next start deletes it.
- On YouTube, the first try does not use your session. It is used only if that try fails, because YouTube can limit accounts that download.
- `.gitignore` excludes cookie files, and git hooks look for cookies in every file and commit message, and block the commit or push. They also search for the exact values in your local cookie files. Turn the hooks on in each clone with `git config core.hooksPath .githooks`.

Chrome warns that the extension can read data on all websites. It needs that to find streams, read the session and show a picture of the video on any site. It looks for the picture only when you open the extension, and does not save it.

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

## License

[MIT](LICENSE). yt-dlp, FFmpeg and Deno are separate programs with their own licenses.
