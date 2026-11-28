"""Durable watch-history store for Local LMS.

Design goals
------------
* **Separate facts.** position, known duration, last activity and completion
  are stored independently.  Opening a page or loading metadata never marks a
  lesson started or complete.
* **Crash & concurrency safe.** Every read-modify-write holds an exclusive
  OS-level lock (``flock``) *and* an in-process lock, re-reads the file, then
  replaces it atomically (temp file + ``fsync`` + ``os.replace``).
* **Never destroy data.** A JSON-damaged history file is reported, never
  silently overwritten with empty history.  Legacy files are backed up before
  conversion and migration is idempotent.

On-disk schema (version 2)::

    {
      "version": 2,
      "lessons":   { "<lesson_id>": {position, duration, completed, started, updated_at} },
      "bookmarks": { "<lesson_id>": [ {id, time, label} ] },
      "last_lesson": { "<course>": "<lesson_id>" },
      "unmapped":  { ... legacy records that could not be mapped ... }
    }
"""

from __future__ import annotations

import json
import os
import secrets
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from urllib.parse import unquote

try:
    import fcntl  # POSIX only (Kali/Linux target)
    _HAVE_FCNTL = True
except ImportError:  # pragma: no cover - non-POSIX fallback
    _HAVE_FCNTL = False

SCHEMA_VERSION = 2


class StoreCorrupt(Exception):
    """Raised when the history file exists but is not valid JSON."""

    def __init__(self, path: str, detail: str):
        self.path = path
        self.detail = detail
        super().__init__(
            f"Watch-history file is unreadable: {path} ({detail}). "
            "It has NOT been modified. Inspect or move it aside, then retry; "
            "a '.legacy-backup.json' copy may also exist next to it."
        )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _empty() -> dict:
    return {
        "version": SCHEMA_VERSION,
        "lessons": {},
        "bookmarks": {},
        "last_lesson": {},
        "unmapped": {},
    }


def _coerce(data: dict) -> dict:
    """Make sure every expected container exists."""
    base = _empty()
    if isinstance(data, dict):
        for key in ("lessons", "bookmarks", "last_lesson", "unmapped"):
            if isinstance(data.get(key), dict):
                base[key] = data[key]
    base["version"] = SCHEMA_VERSION
    return base


# --------------------------------------------------------------------------
# Legacy migration
# --------------------------------------------------------------------------

def _normalize_legacy_key(key: str) -> str:
    """Turn a legacy progress key into a course-relative lesson id.

    Legacy keys were either a raw course-relative path or a generated media
    URL such as ``/video/Course/1.%20Intro/a.mp4``.  Both map to the same
    stable identifier.
    """
    k = unquote(key)
    k = k.replace("\\", "/")
    for prefix in ("/video/", "video/", "/media/", "media/"):
        if k.startswith(prefix):
            k = k[len(prefix):]
            break
    return k.strip("/")


def migrate_legacy(raw: dict, exists=None) -> tuple[dict, bool]:
    """Return ``(v2_data, changed)`` from any legacy structure.

    Pure function: safe to call repeatedly.  Already-v2 data is returned
    unchanged (``changed=False``).  ``exists(lesson_id) -> bool`` optionally
    disambiguates records; anything that cannot be mapped is preserved under
    ``unmapped`` so it stays recoverable.
    """
    if isinstance(raw, dict) and raw.get("version") == SCHEMA_VERSION:
        return _coerce(raw), False

    out = _empty()
    if not isinstance(raw, dict):
        return out, True

    changed = False
    for key, value in raw.items():
        if key == "version":
            continue
        if isinstance(key, str) and key.startswith("last:"):
            course = key[len("last:"):]
            lesson_id = _normalize_legacy_key(value) if isinstance(value, str) else None
            if lesson_id:
                out["last_lesson"][course] = lesson_id
            changed = True
            continue

        # A watched flag.
        lesson_id = _normalize_legacy_key(key)
        watched = bool(value)
        if not lesson_id:
            out["unmapped"][key] = value
            changed = True
            continue
        if exists is not None and not exists(lesson_id):
            # Ambiguous / no longer present: keep recoverable, do not fabricate.
            out["unmapped"][key] = value
            changed = True
            continue
        out["lessons"][lesson_id] = {
            "position": 0.0,
            "duration": None,
            "completed": watched,
            "started": watched,
            "updated_at": _now(),
        }
        changed = True

    return out, changed


# --------------------------------------------------------------------------
# Store
# --------------------------------------------------------------------------

class ProgressStore:
    def __init__(self, path: str, exists=None):
        self.path = os.path.abspath(path)
        self._exists = exists
        self._lock = threading.Lock()
        self.corrupt = False
        self.corrupt_detail = ""
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        # Migrate once at construction so the on-disk file is upgraded and a
        # backup of the original is retained.  A damaged file is flagged
        # (read-only degrade) rather than crashing the app or being replaced.
        try:
            self._ensure_migrated()
        except StoreCorrupt as exc:
            self.corrupt = True
            self.corrupt_detail = str(exc)

    # -- low-level IO --------------------------------------------------------

    def _read_raw(self):
        if not os.path.exists(self.path):
            return None
        with open(self.path, "r", encoding="utf-8") as fh:
            if _HAVE_FCNTL:
                fcntl.flock(fh.fileno(), fcntl.LOCK_SH)
            text = fh.read()
        if not text.strip():
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise StoreCorrupt(self.path, str(exc)) from exc

    def _atomic_write(self, data: dict) -> None:
        directory = os.path.dirname(self.path)
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".progress-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2, ensure_ascii=False)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    @contextmanager
    def _mutate(self):
        """Exclusive read-modify-write with atomic replace.

        Holds an in-process lock and, on POSIX, an exclusive ``flock`` for the
        whole operation, re-reading the latest on-disk data first so concurrent
        writers never clobber one another.
        """
        if self.corrupt:
            # Never write over a damaged history file.
            raise StoreCorrupt(self.path, self.corrupt_detail or "damaged")
        with self._lock:
            # Hold an exclusive lock on a dedicated lock file for the full op.
            lock_path = self.path + ".lock"
            lock_fh = open(lock_path, "a+")
            try:
                if _HAVE_FCNTL:
                    fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
                raw = self._read_raw()
                data = _coerce(raw if raw is not None else _empty())
                yield data
                self._atomic_write(data)
            finally:
                if _HAVE_FCNTL:
                    try:
                        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
                lock_fh.close()

    def _ensure_migrated(self) -> None:
        # Lazy & side-effect free for the common cases: a missing or
        # effectively-empty history file is NOT written here — merely
        # constructing the store never touches disk. The file is created on
        # the first real write, and reads coerce whatever is there into a v2
        # view. Only genuine legacy history is migrated (and backed up) now.
        raw = self._read_raw()  # may raise StoreCorrupt -> surfaced to caller
        if raw is None:
            return
        if isinstance(raw, dict) and raw.get("version") == SCHEMA_VERSION:
            return
        has_history = isinstance(raw, dict) and any(k != "version" for k in raw)
        if not has_history:
            return  # empty legacy ({} or {"version": ...}); upgraded on first write
        # Genuine legacy history: back up the original untouched, then convert.
        backup = os.path.join(
            os.path.dirname(self.path),
            os.path.basename(self.path).rsplit(".", 1)[0] + ".legacy-backup.json",
        )
        if not os.path.exists(backup):
            try:
                self._atomic_write_to(backup, raw)
            except OSError:
                pass
        migrated, _changed = migrate_legacy(raw, self._exists)
        with self._mutate() as data:
            data.clear()
            data.update(migrated)

    @staticmethod
    def _atomic_write_to(path: str, data) -> None:
        directory = os.path.dirname(path)
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".bak-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)

    # -- reads ---------------------------------------------------------------

    def snapshot(self) -> dict:
        if self.corrupt:
            # Degrade to empty in-memory view; the file on disk is preserved.
            return _empty()
        try:
            raw = self._read_raw()
        except StoreCorrupt as exc:
            self.corrupt = True
            self.corrupt_detail = str(exc)
            return _empty()
        return _coerce(raw if raw is not None else _empty())

    def get_lesson(self, lesson_id: str) -> dict:
        return self.snapshot()["lessons"].get(lesson_id, {})

    def course_progress(self, course: str, lesson_ids: list[str]) -> dict:
        """Aggregate completion for a course from its known lesson ids."""
        snap = self.snapshot()
        lessons = snap["lessons"]
        completed = 0
        in_progress = 0
        for lid in lesson_ids:
            rec = lessons.get(lid)
            if not rec:
                continue
            if rec.get("completed"):
                completed += 1
            elif rec.get("started") and (rec.get("position") or 0) > 0:
                in_progress += 1
        return {
            "total": len(lesson_ids),
            "completed": completed,
            "in_progress": in_progress,
            "last_lesson": snap["last_lesson"].get(course),
        }

    def bookmarks(self, lesson_id: str) -> list:
        return list(self.snapshot()["bookmarks"].get(lesson_id, []))

    # -- writes --------------------------------------------------------------

    def record_progress(self, lesson_id: str, position=None, duration=None,
                        started=True) -> dict:
        with self._mutate() as data:
            rec = data["lessons"].setdefault(lesson_id, {
                "position": 0.0, "duration": None,
                "completed": False, "started": False, "updated_at": _now(),
            })
            if position is not None:
                try:
                    rec["position"] = max(0.0, float(position))
                except (TypeError, ValueError):
                    pass
            if duration is not None:
                try:
                    d = float(duration)
                    if d > 0:
                        rec["duration"] = d
                except (TypeError, ValueError):
                    pass
            if started:
                rec["started"] = True
            rec["updated_at"] = _now()
            # Record the most-recently-touched lesson for its course.
            course = lesson_id.split("/", 1)[0]
            data["last_lesson"][course] = lesson_id
            return dict(rec)

    def set_completed(self, lesson_id: str, completed: bool) -> dict:
        with self._mutate() as data:
            rec = data["lessons"].setdefault(lesson_id, {
                "position": 0.0, "duration": None,
                "completed": False, "started": False, "updated_at": _now(),
            })
            rec["completed"] = bool(completed)
            if completed:
                rec["started"] = True
            rec["updated_at"] = _now()
            course = lesson_id.split("/", 1)[0]
            data["last_lesson"].setdefault(course, lesson_id)
            return dict(rec)

    def set_last(self, course: str, lesson_id: str) -> None:
        with self._mutate() as data:
            data["last_lesson"][course] = lesson_id

    # -- bookmarks -----------------------------------------------------------

    def add_bookmark(self, lesson_id: str, time: float, label: str) -> dict:
        bm = {
            "id": secrets.token_hex(6),
            "time": max(0.0, float(time)),
            "label": (label or "").strip()[:200] or "Bookmark",
        }
        with self._mutate() as data:
            lst = data["bookmarks"].setdefault(lesson_id, [])
            lst.append(bm)
            lst.sort(key=lambda b: b["time"])
        return bm

    def rename_bookmark(self, lesson_id: str, bm_id: str, label: str) -> bool:
        with self._mutate() as data:
            for b in data["bookmarks"].get(lesson_id, []):
                if b["id"] == bm_id:
                    b["label"] = (label or "").strip()[:200] or "Bookmark"
                    return True
        return False

    def remove_bookmark(self, lesson_id: str, bm_id: str) -> bool:
        with self._mutate() as data:
            lst = data["bookmarks"].get(lesson_id, [])
            new = [b for b in lst if b["id"] != bm_id]
            if len(new) != len(lst):
                data["bookmarks"][lesson_id] = new
                return True
        return False
