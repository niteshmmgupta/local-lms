"""Build a fictional course library for development and testing.

The fixture library deliberately exercises the awkward cases the real app must
survive: nested sections, repeated section names, duplicate lesson basenames,
1/2/10 numbering, very long titles, Unicode and punctuation (including ``#``,
``%``, ``&``, apostrophes), an empty course, a matching WebVTT caption, and
genuinely playable clips (one longer than 20s so resume at 00:12 is testable).

No real media is shipped: clips are produced by ffmpeg (or copied from a cached
base clip) into a throwaway directory created by the caller with ``mktemp -d``.
"""

from __future__ import annotations

import os
import shutil
import subprocess

# base clip cache (gitignored, not part of the shipping app)
_PROJECT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_CACHE = os.path.join(_PROJECT, ".devcache")
_ASSETS = os.path.join(_CACHE, "assets")

VTT = """WEBVTT

00:00:00.000 --> 00:00:03.000
Welcome to the fixture course.

00:00:03.000 --> 00:00:08.000
This caption proves sidecar WebVTT discovery works.

00:00:12.000 --> 00:00:20.000
You are near the twelve second mark.
"""

VTT_ES = """WEBVTT

00:00:00.000 --> 00:00:03.000
Bienvenido al curso de prueba.

00:00:12.000 --> 00:00:20.000
Estás cerca del segundo doce.
"""


def ffmpeg_path() -> str | None:
    cand = os.environ.get("LMS_FFMPEG") or os.path.join(_CACHE, "ffmpeg")
    if os.path.isfile(cand) and os.access(cand, os.X_OK):
        return cand
    return shutil.which("ffmpeg")


def _ensure_base_clips() -> dict:
    """Return paths to base clips, generating them if the cache is empty."""
    os.makedirs(_ASSETS, exist_ok=True)
    clips = {
        "mp4_25": os.path.join(_ASSETS, "base25.mp4"),
        "mp4_6": os.path.join(_ASSETS, "base6.mp4"),
        "webm_6": os.path.join(_ASSETS, "base6.webm"),
        "cover_blue": os.path.join(_ASSETS, "cover_blue.png"),
        "cover_purple": os.path.join(_ASSETS, "cover_purple.png"),
    }
    if all(os.path.exists(p) for p in clips.values()):
        return clips

    ff = ffmpeg_path()
    if not ff:
        raise RuntimeError(
            "No base clips cached and ffmpeg not found. Set LMS_FFMPEG or place "
            "clips in .devcache/assets/."
        )

    def run(args):
        subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", *args],
                       check=True)

    if not os.path.exists(clips["mp4_25"]):
        run(["-f", "lavfi", "-i", "testsrc=size=320x180:rate=15:duration=25",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=25",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
             "-c:a", "aac", "-b:a", "64k", "-shortest", clips["mp4_25"]])
    if not os.path.exists(clips["mp4_6"]):
        run(["-f", "lavfi", "-i", "testsrc=size=320x180:rate=15:duration=6",
             "-f", "lavfi", "-i", "sine=frequency=660:duration=6",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
             "-c:a", "aac", "-b:a", "64k", "-shortest", clips["mp4_6"]])
    if not os.path.exists(clips["webm_6"]):
        run(["-f", "lavfi", "-i", "testsrc=size=320x180:rate=15:duration=6",
             "-f", "lavfi", "-i", "sine=frequency=550:duration=6",
             "-c:v", "libvpx-vp9", "-b:v", "200k", "-c:a", "libopus", "-shortest",
             clips["webm_6"]])
    for name, color in (("cover_blue", "0x2b6cb0"), ("cover_purple", "0x6b46c1")):
        if not os.path.exists(clips[name]):
            run(["-f", "lavfi", "-i", f"color=c={color}:size=480x270,format=rgb24",
                 "-frames:v", "1", clips[name]])
    return clips


def _put(dest_root: str, rel: str, src: str) -> None:
    dst = os.path.join(dest_root, rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)


def _write(dest_root: str, rel: str, text: str) -> None:
    dst = os.path.join(dest_root, rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, "w", encoding="utf-8") as fh:
        fh.write(text)


# A deliberately gnarly course name plus an apostrophe-in-the-name course,
# to exercise Unicode/punctuation and apostrophe handling end to end.
UNICODE_COURSE = "Désign & Typography — ’Smart‘ #1 100%"
APOS_COURSE = "Ada's Course"


def build_library(dest_root: str) -> dict:
    """Materialise the fixture library under ``dest_root``.

    Returns a dict of useful lesson identifiers for tests to reference.
    """
    clips = _ensure_base_clips()
    os.makedirs(dest_root, exist_ok=True)

    # --- Course 1: Python Basics (artwork, captions, 1/2/10 ordering) -------
    c1 = "Python Basics"
    _put(dest_root, f"{c1}/cover.png", clips["cover_blue"])
    _put(dest_root, f"{c1}/1. Introduction/1. Welcome.mp4", clips["mp4_25"])  # 25s
    _write(dest_root, f"{c1}/1. Introduction/1. Welcome.vtt", VTT)
    _write(dest_root, f"{c1}/1. Introduction/1. Welcome.es.vtt", VTT_ES)
    _put(dest_root, f"{c1}/1. Introduction/2. Course Overview.mp4", clips["mp4_6"])
    _put(dest_root, f"{c1}/2. Core Concepts/1. Variables.mp4", clips["mp4_6"])
    _put(dest_root, f"{c1}/2. Core Concepts/2. Functions.mp4", clips["mp4_6"])
    _put(dest_root, f"{c1}/2. Core Concepts/10. Advanced Topics.mp4", clips["mp4_6"])
    # repeated section name "Core Concepts" nested elsewhere
    _put(dest_root, f"{c1}/Appendix/Core Concepts/Notes.mp4", clips["mp4_6"])

    # --- Course 2: Unicode/punctuation title + duplicate basenames ----------
    c2 = UNICODE_COURSE
    _put(dest_root, f"{c2}/cover.jpg", clips["cover_purple"])
    _put(dest_root, f"{c2}/Lesson #1 — Intro & Overview.mp4", clips["mp4_6"])
    _put(dest_root, f"{c2}/Lesson %20 Tricky's Name.webm", clips["webm_6"])
    # duplicate basename "Intro.mp4" in two different folders
    _put(dest_root, f"{c2}/Module/Intro.mp4", clips["mp4_6"])
    _put(dest_root, f"{c2}/Module Two/Intro.mp4", clips["mp4_6"])

    # --- Course 3: apostrophe in the course name ----------------------------
    _put(dest_root, f"{APOS_COURSE}/1. Getting Started.mp4", clips["mp4_6"])

    # --- Course 4: empty course (no videos) ---------------------------------
    os.makedirs(os.path.join(dest_root, "Empty Course"), exist_ok=True)

    # --- Course 5: edge cases (very long title, broken + non-browser file) --
    c5 = "Edge Cases"
    long_title = ("A really really long lesson title that keeps going and going "
                  "to test truncation and wrapping in the outline and header.mp4")
    _put(dest_root, f"{c5}/Section/{long_title}", clips["mp4_6"])
    # a file that looks like a video but has no valid media (playback error)
    _write(dest_root, f"{c5}/Broken/corrupt.mp4", "this is not a valid mp4 file")
    # a non-browser-friendly container (served, but may not decode in-browser)
    _put(dest_root, f"{c5}/Formats/clip.avi", clips["mp4_6"])

    return {
        "course_python": c1,
        "course_unicode": c2,
        "course_apos": APOS_COURSE,
        "course_empty": "Empty Course",
        "course_edge": c5,
        "welcome": f"{c1}/1. Introduction/1. Welcome.mp4",
        "overview": f"{c1}/1. Introduction/2. Course Overview.mp4",
        "variables": f"{c1}/2. Core Concepts/1. Variables.mp4",
        "advanced": f"{c1}/2. Core Concepts/10. Advanced Topics.mp4",
        "dup_a": f"{c2}/Module/Intro.mp4",
        "dup_b": f"{c2}/Module Two/Intro.mp4",
        "tricky": f"{c2}/Lesson %20 Tricky's Name.webm",
        "apos_lesson": f"{APOS_COURSE}/1. Getting Started.mp4",
        "broken": f"{c5}/Broken/corrupt.mp4",
    }


def build_scale_course(dest_root: str, course="Mega Course", count=320) -> str:
    """Create a course with many lessons by copying one small clip."""
    clips = _ensure_base_clips()
    base = clips["mp4_6"]
    for i in range(1, count + 1):
        section = f"Section {((i - 1) // 40) + 1:02d}"
        _put(dest_root, f"{course}/{section}/{i:03d}. Lesson {i}.mp4", base)
    return course


if __name__ == "__main__":
    import sys
    target = sys.argv[1] if len(sys.argv) > 1 else "./.demo-courses"
    ids = build_library(os.path.abspath(target))
    print("Built fixture library at", os.path.abspath(target))
    for k, v in ids.items():
        print(f"  {k}: {v}")
