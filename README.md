# Local LMS

A lightweight, **offline-first** course player for video courses stored as plain
folders on disk. Open your library, jump straight back into the lesson you left
half-finished, and study with a real player: resume, speed, captions, bookmarks,
autoplay-next, a searchable outline, and keyboard shortcuts — all served locally,
with no internet connection required.

- 📂 Auto-discovers nested course folders and lessons
- ▶️ Resume the exact lesson and timestamp you left, even after a restart
- ✅ Separate **in-progress** and **completed** tracking, per lesson and per course
- 🔖 Named, timestamped bookmarks per lesson
- 💬 Sidecar WebVTT captions (incl. language-tagged tracks)
- ⌨️ Full keyboard control, picture-in-picture, theater mode, 0.5×–2× speed
- 🌓 System / Light / Dark themes, applied before first paint
- 🔐 Optional login (hashed passwords supported), loopback-only by default
- 📴 Works fully offline — all CSS, JS and icons are bundled; fonts are system fonts

---

## Requirements

- Python 3.9+ (developed and tested on 3.14)
- A modern browser (Chromium/Firefox). H.264/AAC MP4 and VP9/Opus WebM play in-browser.

## Quick start (from `~/local-lms`)

```bash
# 1. Create a virtual environment and install dependencies
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 2. Put your course folders in ./courses/ (see "Course layout" below)

# 3. Run it (loopback only, debug off)
python run.py
```

Then open <http://127.0.0.1:5000>.

### On/off switch (recommended for day-to-day use)

Instead of running `python run.py` and pressing Ctrl+C, use the `lms` control
script. It starts the server **detached** (it keeps running after you close the
terminal), health-checks it, and prints the URL:

```bash
./lms            # toggle: start if stopped, stop if running
./lms on         # start in the background
./lms off        # stop
./lms status     # ● ON / ○ OFF + the URL
./lms restart    # stop then start
./lms logs       # follow the server log (Ctrl+C stops following, not the server)
```

It uses the project's venv automatically. Override the port/host or roots with
the usual env vars, e.g. `LMS_PORT=8080 ./lms on`. Tip: add
`alias lms='~/local-lms/lms'` to your `~/.bashrc` so you can just type `lms`
from anywhere.

> If `python3 -m venv venv` reports that `ensurepip` is unavailable (some Debian/Kali
> setups), install the venv package (`sudo apt install python3-venv`) **or** bootstrap
> pip into the venv manually:
> ```bash
> python3 -m venv venv --without-pip
> source venv/bin/activate
> curl -sSL https://bootstrap.pypa.io/get-pip.py | python
> pip install -r requirements.txt
> ```

## Isolated demo launch (does not touch your real library or history)

Both the course root and the writable state directory can be overridden, so you
can try the app against throwaway data without risking your real `courses/` or
`progress.json`:

```bash
source venv/bin/activate

# Fresh, disposable directories
export DEMO_COURSES="$(mktemp -d)"
export DEMO_STATE="$(mktemp -d)"

# Build a fictional fixture library into the demo course root
LMS_FFMPEG="$PWD/.devcache/ffmpeg" \
  python -m tests.fixtures "$DEMO_COURSES"     # needs ffmpeg (see note)

# Launch against the demo roots only
LMS_REQUIRE_OVERRIDE=1 \
LMS_COURSES_DIR="$DEMO_COURSES" \
LMS_STATE_DIR="$DEMO_STATE" \
LMS_PORT=5050 \
python run.py
```

`LMS_REQUIRE_OVERRIDE=1` makes the app **refuse to start** if the course or state
paths are still the production defaults — a guard so a misconfigured demo or test
can never read or write your real data.

> **ffmpeg for fixtures:** `tests/fixtures.py` generates tiny playable clips with
> ffmpeg. If you don't have a system `ffmpeg`, point `LMS_FFMPEG` at any ffmpeg
> binary (e.g. one from `npm i ffmpeg-static`). Generated clips are cached under
> the gitignored `.devcache/` and are never part of the shipped app.

## Running the tests

```bash
source venv/bin/activate
pip install pytest playwright
python -m playwright install chromium        # once; add `install-deps` with sudo on Linux

# Backend tests only (fast, no browser)
python -m pytest tests/test_backend.py

# Everything, including headless-browser acceptance tests
LMS_FFMPEG="$PWD/.devcache/ffmpeg" python -m pytest tests
```

Browser tests auto-skip if Playwright/Chromium is unavailable.

---

## Course layout

Courses are top-level folders under the course root. Sections can nest
arbitrarily; any recognised video file is a lesson.

```
courses/
└── Python Basics/
    ├── cover.png                     # optional artwork (cover/poster/folder/…)
    ├── 1. Introduction/
    │   ├── 1. Welcome.mp4
    │   ├── 1. Welcome.vtt             # captions for "1. Welcome.mp4"
    │   ├── 1. Welcome.es.vtt          # Spanish captions (language-tagged)
    │   └── 2. Course Overview.mp4
    └── 2. Core Concepts/
        ├── 1. Variables.mp4
        ├── 2. Functions.mp4
        └── 10. Advanced Topics.mp4    # numeric sort: 1, 2, 10 (not 1, 10, 2)
```

- **Artwork:** a `cover`, `poster`, `folder`, `thumbnail`, or `artwork` image
  (`.jpg/.png/.webp/.gif`) in a course folder is used as the card image; otherwise
  a typographic fallback is shown.
- **Captions:** a `<lesson-stem>.vtt` or `<lesson-stem>.<lang>.vtt` next to a video
  is offered as a caption track. Only WebVTT is supported.
- **Identifiers:** each lesson has one stable, course-relative identifier (its path
  under the course root). Spaces, apostrophes, `&`, `#`, `%` and Unicode are all
  handled, and names are case-sensitive (Linux-friendly). A course named
  `Nitesh's Course` works exactly as written.
- **Playable formats:** `.mp4/.m4v/.webm/.ogv/.mov` play natively. Other containers
  (`.mkv/.avi/…`) are listed and served (with range support) but marked “not
  playable” if the browser can’t decode them; the original files are never modified.

## Keyboard shortcuts

| Key | Action | Key | Action |
|-----|--------|-----|--------|
| `Space` / `K` | Play / pause | `M` | Mute |
| `J` / `←` | Back 10s | `F` | Fullscreen |
| `L` / `→` | Forward 10s | `T` | Theater mode |
| `N` / `P` | Next / previous lesson | `C` | Captions on/off |
| `B` | Bookmark at current time | `?` | Shortcut help |

Shortcuts are ignored while typing in a field or operating a menu/slider, so
`Space` on a focused button activates it exactly once.

### Mouse / touch gestures (on the video)

| Gesture | Action |
|---------|--------|
| Single click / tap | Play / pause |
| Double click / tap | Fullscreen |
| Press & hold on the **right** half | Fast-forward (speed boost) — release restores your set speed |
| Press & hold on the **left** half | Rewind — release resumes playback |

## Optional login

Login is enabled only when both a username and a password (or password hash) are
set in `config.json`:

```json
{
  "lms_title": "Nitesh's LMS",
  "credentials": { "username": "you", "password_hash": "scrypt:..." }
}
```

- Leave `username`/`password` blank to disable login entirely.
- **Plaintext `password` still works** for backward compatibility, but a hash is
  recommended. Generate one with:
  ```bash
  python -m app.hashpw            # prompts for the password
  ```
  then set `password_hash` and remove the plaintext `password`.
- The session secret is a per-installation random key stored in `secret_key` in the
  state directory (gitignored) — not hard-coded in the source.
- Login gates every page, the media/range and caption endpoints, and all progress /
  bookmark APIs. Use the sign-out button in the header to log out.
- State-changing requests are CSRF-protected.

## Network / LAN access

By default the server binds to **loopback only** (`127.0.0.1`) with debug **off**.
To expose it on your LAN (understand the risk — your media becomes reachable to
other devices), set the host explicitly:

```bash
LMS_HOST=0.0.0.0 LMS_PORT=5000 python run.py
```

## Progress & migration

Watch history lives in `progress.json` in the state directory (schema v2):
playback position, known duration, last activity and completion are stored
**separately**, so merely opening a lesson never marks it started or complete.

- **Automatic migration:** an older `progress.json` (watched flags + `last:<course>`
  entries, keyed by path or by `/video/...` URL) is upgraded to v2 on first run.
  The original is copied to `progress.legacy-backup.json` first, historical watched
  flags become completed lessons, and records that can’t be mapped unambiguously are
  preserved under `unmapped` so nothing is lost. Migration is idempotent.
- **Browser-origin note:** the previous version stored *resume timestamps* only in
  the browser’s `localStorage`, keyed by the absolute media URL. Those are bound to
  the exact host/port you used before and **cannot** be migrated on the server. If
  you previously ran on a different host or port, completion still migrates, but
  fine-grained resume positions start fresh under the new (server-side) system.
- **Safety:** writes are atomic (temp file + `fsync` + rename) under an exclusive
  lock, so concurrent writes stay consistent. A **damaged** `progress.json` is never
  silently overwritten — the app keeps the file untouched, shows an actionable
  warning, and refuses to save new progress until you fix or move the file aside.

## Offline assets

Everything needed to run is bundled locally: CSS, JavaScript and icons are served
from `app/static/` (icons are inline SVG), and typography uses the system font
stack. No fonts, scripts, or styles are fetched from the internet, so the app works
on a fully air-gapped machine.

## Project structure

```
local-lms/
├── run.py                 # entry point (loopback, debug off, threaded)
├── requirements.txt
├── config.json            # title + optional credentials
├── app/
│   ├── __init__.py        # application factory (exposes module-level `app`)
│   ├── config.py          # path overrides + safety guard + secret key
│   ├── library.py         # discovery, stable IDs, containment, captions, artwork
│   ├── store.py           # atomic/locked progress store + legacy migration
│   ├── routes.py          # pages, JSON API, media (range), captions, auth, CSRF
│   ├── hashpw.py          # helper to hash a password for config.json
│   ├── templates/         # base / index / player / login (Jinja)
│   └── static/            # css/app.css, js/{theme,library,player}.js
└── tests/                 # fixtures + backend and browser acceptance tests
```

## Why I built this

Course content is often just folders of videos — hard to browse, easy to lose your
place in. Local LMS turns those folders into a calm, resumable library you can study
from comfortably on a laptop or a phone, entirely offline.
