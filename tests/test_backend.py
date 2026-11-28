"""Backend unit / integration tests."""

import json
import os
import urllib.parse

import pytest

from app.config import ConfigError, load_settings
from app.library import Library, NotFound
from app.store import ProgressStore, migrate_legacy


def q(path):
    return "/".join(urllib.parse.quote(p) for p in path.split("/"))


# --------------------------------------------------------------------------
# configuration safety
# --------------------------------------------------------------------------

def test_require_override_blocks_production_paths(monkeypatch):
    monkeypatch.setenv("LMS_REQUIRE_OVERRIDE", "1")
    monkeypatch.delenv("LMS_COURSES_DIR", raising=False)
    monkeypatch.delenv("LMS_STATE_DIR", raising=False)
    with pytest.raises(ConfigError):
        load_settings()


# --------------------------------------------------------------------------
# library: identity, containment, counts, captions
# --------------------------------------------------------------------------

def test_lesson_identity_and_counts(lms):
    lib = Library(lms.courses_dir)
    assert lib.count_lessons("Python Basics") == 6
    tree = lib.build_tree("Python Basics")
    ids = [l.id for l in lib.flatten_lessons(tree)]
    # 1/2/10 numeric ordering inside "2. Core Concepts"
    core = [i for i in ids if "2. Core Concepts/" in i and i.endswith(".mp4")]
    assert core == [
        "Python Basics/2. Core Concepts/1. Variables.mp4",
        "Python Basics/2. Core Concepts/2. Functions.mp4",
        "Python Basics/2. Core Concepts/10. Advanced Topics.mp4",
    ]


def test_containment_blocks_traversal_and_symlink(lms, tmp_path):
    lib = Library(lms.courses_dir)
    with pytest.raises(NotFound):
        lib.resolve("../../../../etc/passwd")
    with pytest.raises(NotFound):
        lib.resolve("/etc/passwd")
    # symlink escape
    link = os.path.join(lms.courses_dir, "escape")
    try:
        os.symlink("/etc", link)
    except OSError:
        pytest.skip("symlink not permitted")
    with pytest.raises(NotFound):
        lib.resolve("escape/passwd")


def test_case_sensitive_identity(lms):
    lib = Library(lms.courses_dir)
    lib.resolve(lms.ids["welcome"])  # exact case ok
    with pytest.raises(NotFound):
        lib.resolve(lms.ids["welcome"].upper())


def test_caption_discovery(lms):
    lib = Library(lms.courses_dir)
    caps = lib.find_captions(lms.ids["welcome"])
    langs = sorted(c["lang"] for c in caps)
    assert langs == ["es", "und"]


def test_repeated_section_names(lms):
    lib = Library(lms.courses_dir)
    tree = lib.build_tree("Python Basics")
    ids = [l.id for l in lib.flatten_lessons(tree)]
    assert "Python Basics/Appendix/Core Concepts/Notes.mp4" in ids


# --------------------------------------------------------------------------
# store: progress separation, bookmarks
# --------------------------------------------------------------------------

def test_progress_is_separated(lms):
    store = lms.app.extensions["lms"]["store"]
    wid = lms.ids["welcome"]
    # unseen lesson is unstarted
    assert store.get_lesson(wid) == {}
    store.record_progress(wid, position=12.3, duration=25.0)
    rec = store.get_lesson(wid)
    assert rec["position"] == 12.3 and rec["duration"] == 25.0
    assert rec["started"] is True and rec["completed"] is False
    store.set_completed(wid, True)
    assert store.get_lesson(wid)["completed"] is True
    # replay does not clear completion
    store.record_progress(wid, position=0.0)
    assert store.get_lesson(wid)["completed"] is True


def test_bookmarks_crud(lms):
    store = lms.app.extensions["lms"]["store"]
    wid = lms.ids["welcome"]
    bm = store.add_bookmark(wid, 5.0, "Intro point")
    assert store.bookmarks(wid)[0]["label"] == "Intro point"
    assert store.rename_bookmark(wid, bm["id"], "Renamed")
    assert store.bookmarks(wid)[0]["label"] == "Renamed"
    assert store.remove_bookmark(wid, bm["id"])
    assert store.bookmarks(wid) == []


# --------------------------------------------------------------------------
# store: migration idempotency + non-destructive corruption
# --------------------------------------------------------------------------

def test_migration_idempotent_and_backup(lms):
    legacy = {
        "/video/Python%20Basics/1.%20Introduction/1.%20Welcome.mp4": True,
        "Python Basics/2. Core Concepts/1. Variables.mp4": True,
        "last:Python Basics": "/video/Python%20Basics/1.%20Introduction/1.%20Welcome.mp4",
        "Ghost Course/missing.mp4": True,  # unmappable -> recoverable
    }
    with open(lms.progress_file, "w", encoding="utf-8") as fh:
        json.dump(legacy, fh)

    lib = Library(lms.courses_dir)
    exists = lambda i: _exists(lib, i)
    s1 = ProgressStore(lms.progress_file, exists=exists)
    snap1 = s1.snapshot()
    # watched flags preserved as completed
    assert snap1["lessons"][lms.ids["welcome"]]["completed"] is True
    assert snap1["lessons"]["Python Basics/2. Core Concepts/1. Variables.mp4"]["completed"]
    assert snap1["last_lesson"]["Python Basics"] == lms.ids["welcome"]
    # unmappable record kept recoverable, not fabricated
    assert "Ghost Course/missing.mp4" in snap1["unmapped"]
    # legacy backup retained
    backup = os.path.join(lms.state_dir, "progress.legacy-backup.json")
    assert os.path.exists(backup)

    # Idempotent: migrating the already-v2 file again yields identical data.
    s2 = ProgressStore(lms.progress_file, exists=exists)
    assert s2.snapshot() == snap1
    # pure function idempotency
    once, _ = migrate_legacy(legacy, exists)
    twice, changed = migrate_legacy(once, exists)
    assert changed is False
    assert twice["lessons"].keys() == once["lessons"].keys()


def _exists(lib, i):
    try:
        lib.resolve(i)
        return True
    except NotFound:
        return False


def test_corrupt_history_not_overwritten(lms):
    bad = "{ this is not valid json "
    with open(lms.progress_file, "w", encoding="utf-8") as fh:
        fh.write(bad)
    store = ProgressStore(lms.progress_file)
    assert store.corrupt is True
    # reads degrade to empty, file preserved untouched
    assert store.snapshot()["lessons"] == {}
    with open(lms.progress_file, encoding="utf-8") as fh:
        assert fh.read() == bad
    # writes refuse loudly
    from app.store import StoreCorrupt
    with pytest.raises(StoreCorrupt):
        store.record_progress(lms.ids["welcome"], position=1.0)


# --------------------------------------------------------------------------
# HTTP: media, range, mime, api errors
# --------------------------------------------------------------------------

def test_media_range_and_mime(lms):
    wid = lms.ids["welcome"]
    r = lms.client.get("/media/" + q(wid), headers={"Range": "bytes=0-99"})
    assert r.status_code == 206
    assert r.headers["Content-Range"].startswith("bytes 0-99/")
    assert r.headers.get("Accept-Ranges") == "bytes"
    full = lms.client.get("/media/" + q(wid))
    assert full.status_code == 200
    assert full.headers["Content-Type"] == "video/mp4"


def test_missing_media_404(lms):
    r = lms.client.get("/media/" + q("Python Basics/nope.mp4"))
    assert r.status_code == 404


def test_apostrophe_and_unicode_courses_open(lms):
    # apostrophe in the course name (e.g. "Ada's Course")
    r = lms.client.get("/course/" + q(lms.ids["course_apos"]))
    assert r.status_code == 200
    r2 = lms.client.get("/media/" + q(lms.ids["apos_lesson"]))
    assert r2.status_code == 200
    # Unicode + %/#/& course lesson
    r3 = lms.client.get("/media/" + q(lms.ids["tricky"]), headers={"Range": "bytes=0-10"})
    assert r3.status_code == 206


def test_progress_api_validation(lms):
    # unknown lesson -> 404
    r = lms.api_post("/api/progress", {"id": "No/Such.mp4", "position": 1})
    assert r.status_code == 404
    # missing id -> 400
    r = lms.api_post("/api/progress", {"position": 1})
    assert r.status_code == 400
    # valid
    r = lms.api_post("/api/progress", {"id": lms.ids["welcome"], "position": 3.0, "duration": 25})
    assert r.status_code == 200


def test_csrf_required(lms):
    # no token header -> 400
    r = lms.client.post("/api/progress", data=json.dumps({"id": lms.ids["welcome"], "position": 1}),
                        headers={"Content-Type": "application/json"})
    assert r.status_code == 400


def test_opening_course_does_not_mark_started(lms):
    # Rendering a course page must not create progress records.
    lms.client.get("/course/" + q("Python Basics"))
    store = lms.app.extensions["lms"]["store"]
    assert store.snapshot()["lessons"] == {}


# --------------------------------------------------------------------------
# auth
# --------------------------------------------------------------------------

def test_login_required_and_logout(make_lms):
    h = make_lms(credentials={"username": "admin", "password": "secret"})
    # unauthenticated page -> redirect to login
    r = h.client.get("/", follow_redirects=False)
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    # api -> 401
    assert h.client.get("/api/library").status_code == 401
    # media gated too
    assert h.client.get("/media/" + q(h.ids["welcome"])).status_code == 401
    # wrong creds
    r = h.login("admin", "wrong")
    assert b"Invalid" in r.data
    # right creds
    r = h.login("admin", "secret")
    assert r.status_code == 302 and "/login" not in r.headers["Location"]
    assert h.client.get("/api/library").status_code == 200
    # logout
    r = h.client.post("/logout", headers={"X-CSRF-Token": h.csrf()})
    assert r.status_code == 302
    assert h.client.get("/api/library").status_code == 401


def test_password_hash_transition(make_lms):
    from werkzeug.security import generate_password_hash
    h = make_lms(credentials={"username": "u", "password_hash": generate_password_hash("pw")})
    assert h.login("u", "pw").status_code == 302
    assert h.client.get("/api/library").status_code == 200


def test_no_login_when_credentials_blank(lms):
    # default fixture has no credentials -> open access
    assert lms.client.get("/api/library").status_code == 200
