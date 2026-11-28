# Local LMS

A lightweight, offline learning platform that turns a folder of course videos
into a clean, resumable study library. Point it at your course folders, open it
in a browser, and pick up each lesson exactly where you left off — no internet
connection required.

## Features

- **Resume playback** — reopens the exact lesson and timestamp you left, even
  after restarting the app.
- **Progress tracking** — tracks *in progress* and *completed* separately, per
  lesson and per course.
- **Bookmarks** — create, name, and jump to timestamped markers in any lesson.
- **Captions** — automatically detects `.vtt` subtitle files next to a video,
  including language-tagged files (`video.en.vtt`).
- **Full-featured player** — playback speed (0.5×–2×), picture-in-picture,
  theater mode, and both keyboard and mouse/touch controls.
- **Library tools** — instant course search, filters, and an in-course outline
  search.
- **Light and dark themes** — follows your system setting and is remembered
  between visits.
- **Optional login** — enable a username and password if you want it.
- **Fully offline** — all assets are bundled locally; nothing is sent anywhere.

## Requirements

- Python 3.9 or newer
- A modern web browser

## Installation

From the project directory:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

> If `python3 -m venv venv` reports that `ensurepip` is unavailable (common on
> Debian/Kali), install the venv package with `sudo apt install python3-venv`
> and run the command again.

## Running

Use the `lms` control script. It starts the server in the background (it keeps
running after you close the terminal) and prints the address:

```bash
./lms on        # start
./lms off       # stop
./lms           # toggle on/off
./lms status    # show whether it is running, and the address
./lms restart   # restart
./lms logs      # follow the server log
```

Once started, open <http://127.0.0.1:5000> in your browser.

To run it without the script, use `python run.py` and stop it with `Ctrl+C`.

**Tip:** add `alias lms='~/local-lms/lms'` to your `~/.bashrc` so you can run
`lms` from anywhere.

## Adding courses

Place each course in its own folder inside `courses/`. Sub-folders become
sections, and video files become lessons. No configuration is needed.

```
courses/
└── My First Course/
    ├── cover.jpg                 (optional: shown on the course card)
    ├── 1. Introduction/
    │   ├── 1. Welcome.mp4
    │   ├── 1. Welcome.vtt        (optional: captions for that video)
    │   └── 2. Overview.mp4
    └── 2. Getting Started/
        ├── 1. Setup.mp4
        └── 2. First Steps.mp4
```

- Recommended formats for in-browser playback: `.mp4`, `.webm`, `.m4v`, `.mov`.
- Number folders and files (`1.`, `2.`, `10.`) to control their order.
- A `cover.jpg` or `cover.png` in a course folder is used as its card image.
- A `video.vtt` (or `video.en.vtt`) next to a video is offered as captions.

The contents of `courses/` are git-ignored, so your material stays local.

## Controls

**On the video (mouse / touch)**

| Gesture             | Action                                            |
| ------------------- | ------------------------------------------------- |
| Single click / tap  | Play / pause                                      |
| Double click / tap  | Fullscreen                                        |
| Hold the right side | Fast-forward; release to return to normal speed   |
| Hold the left side  | Rewind; release to resume                         |

**Keyboard**

| Key          | Action                  | Key | Action        |
| ------------ | ----------------------- | --- | ------------- |
| `Space` / `K`| Play / pause            | `M` | Mute          |
| `J` / `←`    | Back 10 seconds         | `F` | Fullscreen    |
| `L` / `→`    | Forward 10 seconds      | `T` | Theater mode  |
| `N` / `P`    | Next / previous lesson  | `C` | Captions      |
| `B`          | Bookmark current time   | `?` | Shortcut help |

## Configuration

Settings live in `config.json`:

```json
{
  "lms_title": "My LMS",
  "credentials": { "username": "", "password": "" }
}
```

- **Title** — change `lms_title` to rename your library.
- **Login** — set both `username` and `password` to require sign-in; leave them
  empty to keep access open. For a hashed password, run `python -m app.hashpw`
  and store the result in a `password_hash` field instead of `password`.

## Network access

By default the server listens on `127.0.0.1` only (this machine). To make it
reachable from other devices on your network:

```bash
./lms lan
```

This binds all interfaces and prints the address(es) to open from another
device, for example `http://192.168.1.20:5000`.

On **WSL (Windows)**, that address is the WSL VM's internal IP and is not
directly reachable from phones or other PCs. `./lms lan` prints a one-time
`netsh interface portproxy` command to run in an elevated Windows PowerShell,
which forwards the port from Windows to WSL; you then open
`http://<your-Windows-LAN-IP>:5000` and allow it through the Windows firewall.
(Windows 11 users can alternatively enable mirrored networking in `.wslconfig`.)

To use a different port: `LMS_PORT=8080 ./lms on` (or `./lms lan`).

## Troubleshooting

**A lesson shows an endless loading spinner.** The server is serving the file,
but your browser can't decode it. Downloaded courses are often encoded with
**H.265/HEVC** video or **AC-3/E-AC-3** audio, which browsers don't play.
After about 15 seconds the player now shows a message with next steps.

To check a file's codecs (requires `ffprobe`/`ffmpeg`):

```bash
ffprobe -v error -show_entries stream=codec_name -of default=nw=1 "path/to/video.mp4"
```

If you see `hevc` or `ac3`/`eac3`, re-encode to browser-friendly H.264 + AAC
(this creates a new file and leaves the original untouched):

```bash
ffmpeg -i "input.mp4" -c:v libx264 -c:a aac -movflags +faststart "output.mp4"
```

Formats like `.mkv` and `.avi` are listed but marked "not playable" when the
browser can't decode them; the player offers the next lesson or a download.

## Notes

- **Data safety** — progress is saved atomically and never silently discarded.
  Missing or unplayable files produce a clear message, and original media is
  never modified.

## Development

```bash
source venv/bin/activate
pip install pytest playwright
python -m playwright install chromium        # once

# Run the test suite (browser tests skip automatically if Chromium is absent)
LMS_FFMPEG="$PWD/.devcache/ffmpeg" python -m pytest tests
```

To run against throwaway data without touching your real library:

```bash
export LMS_REQUIRE_OVERRIDE=1
export LMS_COURSES_DIR="$(mktemp -d)"
export LMS_STATE_DIR="$(mktemp -d)"
python -m tests.fixtures "$LMS_COURSES_DIR"   # build a sample library (needs ffmpeg)
LMS_PORT=5050 python run.py
```

Project layout:

```
app/            Flask backend, templates, and static assets
tests/          Test suite and fixtures
run.py          Application entry point
lms             Start/stop control script
config.json     Title and optional credentials
courses/        Your course folders (git-ignored)
```
