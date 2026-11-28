<div align="center">

# 🎬 Local LMS

**Turn a folder of course videos into a clean, resumable study library — 100% offline.**

Open your library → jump back into the exact lesson and timestamp you left → keep studying.

</div>

---

## ✨ What you get

| | |
|---|---|
| ▶️ **Resume anywhere** | Reopens the exact lesson + timestamp you left — even after a restart |
| ✅ **Progress tracking** | Separate *in-progress* and *completed*, per lesson and per course |
| 🔖 **Bookmarks** | Name and jump to important moments in any lesson |
| 💬 **Captions** | Auto-detects `.vtt` subtitle files sitting next to your videos |
| ⚡ **Real player** | Speed 0.5×–2×, picture-in-picture, theater mode, keyboard + gestures |
| 🔎 **Search & filter** | Find courses instantly; search inside a course's outline |
| 🌓 **Light / Dark** | System-aware theme, remembered between visits |
| 🔐 **Optional login** | Turn on a username + password if you want |
| 📴 **Fully offline** | No internet needed — nothing is sent anywhere |

---

## 🚀 Get started (3 steps)

```bash
# 1 — set up (first time only)
cd ~/local-lms
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 2 — add your courses  →  drop folders into ./courses/  (see below)

# 3 — turn it on
./lms on
```

Now open **http://127.0.0.1:5000** in your browser. 🎉

> 💡 First time setting up a venv and it complains about `ensurepip`? Run
> `sudo apt install python3-venv` (Debian/Kali) and repeat step 1.

---

## 🔌 The on/off switch

No need to keep a terminal open or press Ctrl+C. Use the `lms` script:

```bash
./lms           # toggle: turn on if off, off if on
./lms on        # start (keeps running after you close the terminal)
./lms off       # stop
./lms status    # ● ON / ○ OFF + the address
./lms restart   # restart
./lms logs      # watch the log
```

> ⭐ **Tip:** add `alias lms='~/local-lms/lms'` to your `~/.bashrc`, then just type
> `lms` from anywhere to flip it on and off.

---

## 📂 Where to put your courses

Put each course in **its own folder** inside `courses/`. Sub-folders become
sections; video files become lessons. No setup required.

```
courses/
└── My First Course/
    ├── cover.jpg                 ← optional course image
    ├── 1. Introduction/
    │   ├── 1. Welcome.mp4
    │   ├── 1. Welcome.vtt        ← optional captions for that video
    │   └── 2. Overview.mp4
    └── 2. Getting Started/
        ├── 1. Setup.mp4
        └── 2. First Steps.mp4
```

- 🎬 Best formats: `.mp4`, `.webm`, `.m4v`, `.mov`
- 🔢 Number items (`1.`, `2.`, `10.`) to control the order
- 🖼️ A `cover.jpg`/`cover.png` in a course folder becomes its card image
- 💬 Captions: a `video.vtt` (or `video.en.vtt`) next to the video is picked up automatically

Your course files never leave your machine — the `courses/` folder is git-ignored.

---

## 🎮 Controls

**On the video (mouse / touch)**

| Do this | Get this |
|---|---|
| Single click / tap | Play / pause |
| Double click / tap | Fullscreen |
| Hold the **right** side | Fast-forward (release = back to normal speed) |
| Hold the **left** side | Rewind (release = resume) |

**Keyboard**

| Key | Action | Key | Action |
|---|---|---|---|
| `Space` / `K` | Play / pause | `M` | Mute |
| `J` / `←` | Back 10s | `F` | Fullscreen |
| `L` / `→` | Forward 10s | `T` | Theater mode |
| `N` / `P` | Next / previous lesson | `C` | Captions |
| `B` | Bookmark here | `?` | Show all shortcuts |

---

## 🔐 Optional login

Login is **off by default**. To turn it on, edit `config.json`:

```json
{
  "lms_title": "My LMS",
  "credentials": { "username": "you", "password": "your-password" }
}
```

Leave `username`/`password` empty to keep it open. Prefer a hashed password?
Run `python -m app.hashpw`, then put the result in a `"password_hash"` field
instead of `"password"`.

You can also change `"lms_title"` to whatever you want your library to be called.

---

## 🛠️ Good to know

- **Private & loopback by default** — runs on `127.0.0.1` only. To open it to other
  devices on your network (optional): `LMS_HOST=0.0.0.0 ./lms on`.
- **Your data is safe** — progress is saved atomically and never silently wiped. If a
  video file is missing or unplayable, you get a clear message and the original file
  is never touched.
- **Different port:** `LMS_PORT=8080 ./lms on`.

<details>
<summary>🧪 For developers (tests & isolated demo)</summary>

```bash
source venv/bin/activate
pip install pytest playwright
python -m playwright install chromium        # once

# run tests (browser tests auto-skip if Chromium isn't installed)
LMS_FFMPEG="$PWD/.devcache/ffmpeg" python -m pytest tests

# run against throwaway data (never touches your real library):
export LMS_REQUIRE_OVERRIDE=1
export LMS_COURSES_DIR="$(mktemp -d)"
export LMS_STATE_DIR="$(mktemp -d)"
python -m tests.fixtures "$LMS_COURSES_DIR"   # build a sample library (needs ffmpeg)
LMS_PORT=5050 python run.py
```

Project layout: `app/` (Flask backend + templates + static), `tests/`,
`run.py` (entry point), `lms` (on/off script).

</details>

---

<div align="center">
Made for studying offline. Everything stays on your machine. 💚
</div>
