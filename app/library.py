"""Course library discovery for Local LMS.

Responsibilities
----------------
* Walk the configured course root to build nested section/lesson trees.
* Produce ONE stable, course-relative identifier per lesson, kept separate
  from the display name and from the generated media URL.
* Enforce path containment (symlinks resolved, no escape from the root).
* Discover sidecar WebVTT captions and course artwork.
* Count lessons cheaply (no video is opened; durations are never probed here).

A lesson identifier is the lesson's path **relative to the course root**, using
POSIX separators and the exact on-disk (case-sensitive) bytes decoded as text.
Example: ``Python Basics/1. Intro/welcome.mp4``.  The first path segment is the
course name.  The identifier survives spaces, apostrophes, ``&``, ``#``, ``%``
and Unicode because it is only ever transported as a JSON string or inside a
percent-encoded URL path segment.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass, field

VIDEO_EXTS = {
    ".mp4", ".mkv", ".avi", ".mov", ".m4v", ".webm",
    ".flv", ".wmv", ".mpeg", ".mpg", ".ogv", ".ogg",
}

# Extensions that reliably play in a <video> element without transcoding.
BROWSER_FRIENDLY_EXTS = {".mp4", ".m4v", ".webm", ".ogv", ".ogg", ".mov"}

MIME_BY_EXT = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".ogv": "video/ogg",
    ".ogg": "video/ogg",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
    ".flv": "video/x-flv",
    ".wmv": "video/x-ms-wmv",
    ".mpeg": "video/mpeg",
    ".mpg": "video/mpeg",
    ".vtt": "text/vtt; charset=utf-8",
}

ARTWORK_NAMES = (
    "cover", "poster", "folder", "thumbnail", "thumb", "artwork",
)
ARTWORK_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif")

# A loose two-letter/region language tag used to detect sidecars like
# ``lesson.en.vtt`` or ``lesson.pt-BR.vtt``.
_LANG_RE = re.compile(r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})?$")

_SORT_RE = re.compile(r"^\[?(\d+(?:\.\d+)*)")


def natural_sort_key(name: str):
    """Sort ``1``, ``2``, ``10`` numerically while keeping names stable.

    Entries that begin with a (possibly dotted) number sort by that number
    first; everything else sorts case-insensitively after the numbered items.
    A final literal name is always appended so equal numeric prefixes keep a
    deterministic (case-sensitive) order.
    """
    match = _SORT_RE.match(name)
    if match:
        try:
            nums = [int(x) for x in match.group(1).split(".")]
            return (0, nums, name.casefold(), name)
        except ValueError:
            pass
    return (1, [], name.casefold(), name)


class LibraryError(Exception):
    """Base class for library lookup failures."""


class NotFound(LibraryError):
    """Requested course/lesson/file does not exist inside the course root."""


@dataclass
class Lesson:
    id: str            # course-relative POSIX path, e.g. "Course/1. Intro/a.mp4"
    name: str          # display name (file basename)
    course: str        # top-level course folder name
    playable: bool     # extension plays natively in the browser
    ext: str

    def as_dict(self) -> dict:
        return {
            "type": "lesson",
            "id": self.id,
            "name": self.name,
            "playable": self.playable,
        }


@dataclass
class Section:
    id: str            # course-relative POSIX path of the folder
    name: str
    children: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "type": "section",
            "id": self.id,
            "name": self.name,
            "children": [c.as_dict() for c in self.children],
        }


class Library:
    """Filesystem-backed course library rooted at a single directory."""

    def __init__(self, courses_dir: str, cache_path: str | None = None):
        self.courses_dir = os.path.abspath(courses_dir)
        self._real_root = os.path.realpath(self.courses_dir)
        self._cache_path = cache_path
        self._catalog_cache: dict | None = None
        self._catalog_sig = None
        self._lock = threading.Lock()

    # -- containment ---------------------------------------------------------

    def resolve(self, rel: str) -> str:
        """Resolve a course-relative identifier to an absolute on-disk path.

        Raises :class:`NotFound` if the path escapes the course root (after
        resolving symlinks) or does not exist.  The same boundary is applied
        for both discovery and serving.
        """
        if rel is None:
            raise NotFound("empty path")
        # Normalise separators but keep the raw characters otherwise.
        rel = rel.replace("\\", "/").strip("/")
        if not rel:
            raise NotFound("empty path")
        # Reject obviously hostile absolute paths early.
        if rel.startswith("/") or (len(rel) > 1 and rel[1] == ":"):
            raise NotFound("absolute path rejected")

        candidate = os.path.join(self._real_root, *rel.split("/"))
        real = os.path.realpath(candidate)
        # Containment: the resolved target must be the root itself or live
        # strictly inside it.  realpath collapses ``..`` and follows symlinks,
        # so this also blocks symlink escapes and cyclic links.
        if real != self._real_root and not real.startswith(self._real_root + os.sep):
            raise NotFound("path outside course root")
        if not os.path.exists(real):
            raise NotFound(rel)
        return real

    def rel_id(self, abs_path: str) -> str:
        """Return the course-relative POSIX identifier for an absolute path."""
        rel = os.path.relpath(os.path.realpath(abs_path), self._real_root)
        return rel.replace(os.sep, "/")

    # -- discovery -----------------------------------------------------------

    def list_course_names(self) -> list[str]:
        if not os.path.isdir(self._real_root):
            return []
        names = []
        with os.scandir(self._real_root) as it:
            for entry in it:
                try:
                    if entry.is_dir(follow_symlinks=True):
                        names.append(entry.name)
                except OSError:
                    continue
        names.sort(key=natural_sort_key)
        return names

    def _is_video(self, name: str) -> bool:
        return os.path.splitext(name)[1].lower() in VIDEO_EXTS

    def build_tree(self, course: str) -> Section:
        """Build the nested section/lesson tree for a single course."""
        course_abs = self.resolve(course)
        if not os.path.isdir(course_abs):
            raise NotFound(course)
        root = Section(id=course, name=course)
        self._walk_into(course_abs, course, root)
        return root

    def _walk_into(self, abs_dir: str, rel_dir: str, section: Section) -> None:
        try:
            entries = list(os.scandir(abs_dir))
        except OSError:
            return
        entries.sort(key=lambda e: natural_sort_key(e.name))
        for entry in entries:
            rel = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
            try:
                is_dir = entry.is_dir(follow_symlinks=True)
            except OSError:
                continue
            if is_dir:
                child = Section(id=rel, name=entry.name)
                self._walk_into(entry.path, rel, child)
                # Keep empty folders so the outline reflects reality, but only
                # if they or their descendants contain something.
                section.children.append(child)
            elif self._is_video(entry.name):
                ext = os.path.splitext(entry.name)[1].lower()
                section.children.append(
                    Lesson(
                        id=rel,
                        name=entry.name,
                        course=section.id.split("/")[0] if "/" in section.id else section.id,
                        playable=ext in BROWSER_FRIENDLY_EXTS,
                        ext=ext,
                    )
                )

    def flatten_lessons(self, section: Section) -> list[Lesson]:
        """Depth-first ordered list of lessons (the canonical course order)."""
        out: list[Lesson] = []

        def rec(node):
            for child in node.children:
                if isinstance(child, Section):
                    rec(child)
                else:
                    out.append(child)

        rec(section)
        return out

    def count_lessons(self, course: str) -> int:
        """Count playable+non-playable lessons without opening any file."""
        try:
            course_abs = self.resolve(course)
        except NotFound:
            return 0
        total = 0
        for _root, _dirs, files in os.walk(course_abs):
            for f in files:
                if self._is_video(f):
                    total += 1
        return total

    def lesson_ids(self, course: str) -> list[str]:
        try:
            tree = self.build_tree(course)
        except NotFound:
            return []
        return [l.id for l in self.flatten_lessons(tree)]

    # -- captions & artwork --------------------------------------------------

    def find_captions(self, lesson_id: str) -> list[dict]:
        """Discover sidecar WebVTT captions next to a lesson.

        Matches ``<stem>.vtt`` and language-tagged ``<stem>.<lang>.vtt``.
        Returns a list of ``{lang, label, id}`` dicts (``id`` is a caption
        identifier usable with the caption route).
        """
        try:
            lesson_abs = self.resolve(lesson_id)
        except NotFound:
            return []
        directory = os.path.dirname(lesson_abs)
        stem = os.path.splitext(os.path.basename(lesson_abs))[0]
        results: list[dict] = []
        try:
            entries = sorted(os.listdir(directory))
        except OSError:
            return []
        for fname in entries:
            if not fname.lower().endswith(".vtt"):
                continue
            base = fname[: -len(".vtt")]
            if base == stem:
                results.append(self._caption_entry(lesson_id, fname, None))
            elif base.startswith(stem + "."):
                lang = base[len(stem) + 1:]
                if _LANG_RE.match(lang):
                    results.append(self._caption_entry(lesson_id, fname, lang))
        # Deterministic order: the untagged (default) track first, then by lang.
        results.sort(key=lambda c: (c["lang"] != "und", c["lang"]))
        return results

    def _caption_entry(self, lesson_id: str, fname: str, lang: str | None) -> dict:
        directory_rel = lesson_id.rsplit("/", 1)[0] if "/" in lesson_id else ""
        cap_id = f"{directory_rel}/{fname}" if directory_rel else fname
        label = self._lang_label(lang) if lang else "Captions"
        return {"id": cap_id, "lang": lang or "und", "label": label}

    @staticmethod
    def _lang_label(lang: str) -> str:
        base = lang.split("-")[0].lower()
        names = {
            "en": "English", "es": "Spanish", "fr": "French", "de": "German",
            "pt": "Portuguese", "it": "Italian", "nl": "Dutch", "hi": "Hindi",
            "ja": "Japanese", "zh": "Chinese", "ru": "Russian", "ar": "Arabic",
            "ko": "Korean",
        }
        label = names.get(base, lang.upper())
        if "-" in lang:
            label += f" ({lang.split('-', 1)[1].upper()})"
        return label

    def find_artwork(self, course: str) -> str | None:
        """Return the caption/art *identifier* of a course cover image, if any."""
        try:
            course_abs = self.resolve(course)
        except NotFound:
            return None
        try:
            entries = {e.lower(): e for e in os.listdir(course_abs)}
        except OSError:
            return None
        for base in ARTWORK_NAMES:
            for ext in ARTWORK_EXTS:
                key = f"{base}{ext}"
                if key in entries:
                    return f"{course}/{entries[key]}"
        return None

    # -- catalog (cheap, cached) --------------------------------------------

    def catalog_signature(self):
        """A cheap, JSON-able signature of the top-level course set.

        Uses each top-level course folder's own mtime (which changes when
        lessons are added/removed directly in it). Deeper edits are picked up
        with the explicit Rescan action.
        """
        try:
            st = os.stat(self._real_root)
        except OSError:
            return None
        sig = [["@root", st.st_mtime_ns]]
        for name in self.list_course_names():
            try:
                cst = os.stat(os.path.join(self._real_root, name))
                sig.append([name, cst.st_mtime_ns])
            except OSError:
                sig.append([name, 0])
        return sig

    def build_catalog(self):
        """List courses with lesson counts and artwork.

        Each course is walked exactly once for its count; no videos are opened
        and no durations are probed. Completion is derived later from stored
        progress by course prefix, so no second walk is needed here.
        """
        courses = []
        for name in self.list_course_names():
            courses.append(
                {
                    "name": name,
                    "lesson_count": self.count_lessons(name),
                    "artwork": self.find_artwork(name),
                }
            )
        return courses

    def _load_disk_cache(self):
        if not self._cache_path or not os.path.exists(self._cache_path):
            return None
        try:
            with open(self._cache_path, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def _save_disk_cache(self, data) -> None:
        if not self._cache_path:
            return
        try:
            tmp = self._cache_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            os.replace(tmp, self._cache_path)
        except OSError:
            pass

    def catalog(self, refresh: bool = False):
        """Return the catalog, cached in memory and on disk.

        The on-disk cache makes a server restart instant unless a top-level
        course folder changed since the last scan.
        """
        with self._lock:
            sig = self.catalog_signature()
            if not refresh and self._catalog_cache is not None and self._catalog_sig == sig:
                return self._catalog_cache
            if not refresh:
                disk = self._load_disk_cache()
                if disk and disk.get("sig") == sig:
                    cat = {"built_at": disk.get("built_at", time.time()),
                           "courses": disk.get("courses", [])}
                    self._catalog_cache = cat
                    self._catalog_sig = sig
                    return cat
            cat = {"built_at": time.time(), "courses": self.build_catalog()}
            self._catalog_cache = cat
            self._catalog_sig = sig
            self._save_disk_cache({"sig": sig, "built_at": cat["built_at"], "courses": cat["courses"]})
            return cat

    def invalidate(self):
        with self._lock:
            self._catalog_cache = None
            self._catalog_sig = None
            if self._cache_path and os.path.exists(self._cache_path):
                try:
                    os.remove(self._cache_path)
                except OSError:
                    pass
