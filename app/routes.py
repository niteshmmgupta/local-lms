"""HTTP routes for Local LMS."""

from __future__ import annotations

import functools
import mimetypes
import os
import secrets

from flask import (
    Blueprint, abort, current_app, flash, jsonify, redirect, render_template,
    request, send_file, session, url_for,
)
from werkzeug.security import check_password_hash

from .library import MIME_BY_EXT, NotFound
from .store import StoreCorrupt

bp = Blueprint("lms", __name__)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _lib():
    return current_app.extensions["lms"]["library"]


def _store():
    return current_app.extensions["lms"]["store"]


def _settings():
    return current_app.extensions["lms"]["settings"]


def _login_enabled() -> bool:
    creds = _settings().credentials or {}
    user = creds.get("username")
    has_secret = bool(creds.get("password") or creds.get("password_hash"))
    return bool(user and has_secret)


def _check_credentials(username: str, password: str) -> bool:
    creds = _settings().credentials or {}
    if username != creds.get("username"):
        return False
    if creds.get("password_hash"):
        return check_password_hash(creds["password_hash"], password or "")
    stored = creds.get("password")
    if stored is None:
        return False
    # Constant-time comparison for the compatible plaintext path.
    return secrets.compare_digest(str(stored), password or "")


def login_required(view):
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        if _login_enabled() and not session.get("user"):
            if request.path.startswith("/api/") or request.path.startswith("/media/") \
               or request.path.startswith("/caption/") or request.path.startswith("/art/"):
                abort(401)
            return redirect(url_for("lms.login", next=request.full_path))
        return view(*args, **kwargs)

    return wrapper


def _csrf_token() -> str:
    token = session.get("csrf")
    if not token:
        token = secrets.token_hex(16)
        session["csrf"] = token
    return token


def require_csrf():
    token = session.get("csrf")
    sent = (
        request.headers.get("X-CSRF-Token")
        or (request.form.get("csrf_token") if request.form else None)
        # sendBeacon() cannot set headers; allow a same-origin query token for it.
        or request.args.get("csrf")
    )
    if not token or not sent or not secrets.compare_digest(token, sent):
        abort(400, description="Invalid or missing CSRF token")


@bp.app_errorhandler(StoreCorrupt)
def _handle_corrupt(exc: StoreCorrupt):
    return jsonify({"error": "history_corrupt", "message": str(exc)}), 503


# ---------------------------------------------------------------------------
# resume logic
# ---------------------------------------------------------------------------

def _lesson_title(lesson_id: str) -> str:
    return lesson_id.rsplit("/", 1)[-1]


def compute_continue(limit_exists=True):
    """The single most-recently-touched unfinished, still-playable lesson."""
    store = _store()
    lib = _lib()
    snap = store.snapshot()
    best = None
    for lid, rec in snap["lessons"].items():
        if rec.get("completed") or not rec.get("started"):
            continue
        if (rec.get("position") or 0) <= 0:
            continue
        if best is None or rec.get("updated_at", "") > best[1].get("updated_at", ""):
            best = (lid, rec)
    if not best:
        return None
    lid, rec = best
    try:
        lib.resolve(lid)
    except NotFound:
        return None
    ext = os.path.splitext(lid)[1].lower()
    from .library import BROWSER_FRIENDLY_EXTS
    if ext not in BROWSER_FRIENDLY_EXTS:
        return None
    course = lid.split("/", 1)[0]
    return {
        "course": course,
        "lessonId": lid,
        "title": _lesson_title(lid),
        "position": rec.get("position") or 0,
        "duration": rec.get("duration"),
        "url": url_for("lms.media", lesson=lid),
    }


def course_card_action(progress: dict) -> str:
    total = progress["total"]
    completed = progress["completed"]
    if total and completed >= total:
        return "review"
    if completed or progress["in_progress"] or progress.get("last_lesson"):
        return "resume"
    return "start"


def build_library_payload():
    lib = _lib()
    store = _store()
    catalog = lib.catalog()
    snap = store.snapshot()
    lessons = snap["lessons"]
    last_lesson = snap["last_lesson"]

    # One pass over stored progress, bucketed by course (first path segment).
    # This avoids walking each course a second time just to count completion.
    agg = {}
    for lid, rec in lessons.items():
        course = lid.split("/", 1)[0]
        a = agg.setdefault(course, {"completed": 0, "in_progress": 0, "last": ""})
        if rec.get("completed"):
            a["completed"] += 1
        elif rec.get("started") and (rec.get("position") or 0) > 0:
            a["in_progress"] += 1
        ua = rec.get("updated_at", "")
        if ua > a["last"]:
            a["last"] = ua

    courses_out = []
    for c in catalog["courses"]:
        name = c["name"]
        a = agg.get(name, {"completed": 0, "in_progress": 0, "last": ""})
        total = c["lesson_count"]
        prog = {
            "total": total,
            "completed": min(a["completed"], total) if total else a["completed"],
            "in_progress": a["in_progress"],
            "last_lesson": last_lesson.get(name),
        }
        courses_out.append({
            "name": name,
            "title": name,
            "lessonCount": total,
            "completed": prog["completed"],
            "inProgress": prog["in_progress"],
            "action": course_card_action(prog),
            "artwork": url_for("lms.art", art=c["artwork"]) if c["artwork"] else None,
            "lastActivity": a["last"] or None,
            "url": url_for("lms.course_page", course=name),
        })
    return {
        "title": _settings().title,
        "courses": courses_out,
        "continue": compute_continue(),
        "warning": (
            "Your watch-history file could not be read and has been left "
            "untouched. New progress will not be saved until it is fixed. "
            + store.corrupt_detail
        ) if store.corrupt else None,
    }


# ---------------------------------------------------------------------------
# auth routes
# ---------------------------------------------------------------------------

@bp.route("/login", methods=["GET", "POST"])
def login():
    if not _login_enabled():
        session["user"] = "public"
        return redirect(url_for("lms.home"))

    error = None
    if request.method == "POST":
        require_csrf()
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        if _check_credentials(username, password):
            session.clear()
            session["user"] = username
            _csrf_token()
            nxt = request.args.get("next") or request.form.get("next")
            if nxt and nxt.startswith("/"):
                return redirect(nxt)
            return redirect(url_for("lms.home"))
        error = "Invalid username or password."
        flash(error, "danger")

    return render_template(
        "login.html",
        lms_title=_settings().title,
        csrf_token=_csrf_token(),
        error=error,
        next=request.args.get("next", ""),
    )


@bp.route("/logout", methods=["POST"])
def logout():
    require_csrf()
    session.clear()
    return redirect(url_for("lms.login"))


# ---------------------------------------------------------------------------
# pages
# ---------------------------------------------------------------------------

@bp.route("/")
@login_required
def home():
    payload = build_library_payload()
    return render_template(
        "index.html",
        lms_title=_settings().title,
        library=payload,
        csrf_token=_csrf_token(),
        login_enabled=_login_enabled(),
    )


@bp.route("/course/<path:course>")
@login_required
def course_page(course):
    lib = _lib()
    try:
        tree = lib.build_tree(course)
    except NotFound:
        abort(404)
    lessons = lib.flatten_lessons(tree)
    if not lessons:
        # Empty course: still render, player shows an empty state.
        pass
    store = _store()
    snap = store.snapshot()
    progress_map = {
        l.id: snap["lessons"].get(l.id, {}) for l in lessons if l.id in snap["lessons"]
    }
    ordered = [{"id": l.id, "title": l.name, "playable": l.playable,
                "url": url_for("lms.media", lesson=l.id)} for l in lessons]

    # Decide default selected lesson.
    requested = request.args.get("lesson")
    resume = compute_course_resume(course, lessons, snap)
    selected = None
    if requested and any(l.id == requested for l in lessons):
        selected = requested
    elif resume:
        selected = resume["lessonId"]
    elif ordered:
        selected = next((o["id"] for o in ordered if o["playable"]), ordered[0]["id"])

    payload = {
        "course": course,
        "tree": tree.as_dict(),
        "ordered": ordered,
        "progress": progress_map,
        "lastLesson": snap["last_lesson"].get(course),
        "selected": selected,
        "resume": resume,
        "autoplay": request.args.get("autoplay") == "1",
    }
    return render_template(
        "player.html",
        lms_title=_settings().title,
        course_name=course,
        course_data=payload,
        csrf_token=_csrf_token(),
        login_enabled=_login_enabled(),
    )


def compute_course_resume(course, lessons, snap):
    """Pick the resume target for a course.

    * in-progress (started, not complete) most-recent lesson -> resume it;
    * else if everything started is complete -> next unstarted playable lesson;
    * else first playable lesson (start);
    * fully complete course -> review (first playable lesson, action=review).
    """
    recs = snap["lessons"]
    playable = [l for l in lessons if l.playable]
    if not playable:
        return None

    # Most recently touched, started-but-not-complete.
    in_progress = [
        l for l in playable
        if recs.get(l.id, {}).get("started") and not recs.get(l.id, {}).get("completed")
        and (recs.get(l.id, {}).get("position") or 0) > 0
    ]
    if in_progress:
        in_progress.sort(key=lambda l: recs.get(l.id, {}).get("updated_at", ""), reverse=True)
        target = in_progress[0]
        rec = recs.get(target.id, {})
        return {"action": "resume", "lessonId": target.id, "title": target.name,
                "position": rec.get("position") or 0}

    total = len(playable)
    completed = sum(1 for l in playable if recs.get(l.id, {}).get("completed"))
    if completed >= total:
        first = playable[0]
        return {"action": "review", "lessonId": first.id, "title": first.name,
                "position": 0}

    # Next unstarted playable lesson (first not completed/started).
    for l in playable:
        rec = recs.get(l.id, {})
        if not rec.get("completed") and not rec.get("started"):
            action = "resume" if completed else "start"
            return {"action": action, "lessonId": l.id, "title": l.name, "position": 0}

    first = playable[0]
    return {"action": "start", "lessonId": first.id, "title": first.name, "position": 0}


# ---------------------------------------------------------------------------
# JSON API
# ---------------------------------------------------------------------------

@bp.route("/api/library")
@login_required
def api_library():
    return jsonify(build_library_payload())


@bp.route("/api/refresh", methods=["POST"])
@login_required
def api_refresh():
    require_csrf()
    _lib().invalidate()
    return jsonify(build_library_payload())


@bp.route("/api/lesson/<path:lesson>")
@login_required
def api_lesson(lesson):
    lib = _lib()
    try:
        lib.resolve(lesson)
    except NotFound:
        abort(404)
    store = _store()
    return jsonify({
        "id": lesson,
        "progress": store.get_lesson(lesson),
        "bookmarks": store.bookmarks(lesson),
        "captions": [
            {**c, "url": url_for("lms.caption", cap=c["id"])}
            for c in lib.find_captions(lesson)
        ],
    })


def _known_lesson_or_404(lesson_id: str):
    try:
        _lib().resolve(lesson_id)
    except NotFound:
        abort(404, description="Unknown lesson")


@bp.route("/api/progress", methods=["POST"])
@login_required
def api_progress():
    require_csrf()
    data = request.get_json(silent=True) or {}
    lesson_id = data.get("id")
    if not isinstance(lesson_id, str) or not lesson_id:
        abort(400, description="missing lesson id")
    _known_lesson_or_404(lesson_id)
    rec = _store().record_progress(
        lesson_id,
        position=data.get("position"),
        duration=data.get("duration"),
        started=bool(data.get("started", True)),
    )
    return jsonify({"status": "ok", "progress": rec})


@bp.route("/api/complete", methods=["POST"])
@login_required
def api_complete():
    require_csrf()
    data = request.get_json(silent=True) or {}
    lesson_id = data.get("id")
    if not isinstance(lesson_id, str) or not lesson_id:
        abort(400, description="missing lesson id")
    _known_lesson_or_404(lesson_id)
    rec = _store().set_completed(lesson_id, bool(data.get("completed", True)))
    return jsonify({"status": "ok", "progress": rec})


@bp.route("/api/bookmark", methods=["POST", "PATCH", "DELETE"])
@login_required
def api_bookmark():
    require_csrf()
    data = request.get_json(silent=True) or {}
    lesson_id = data.get("id")
    if not isinstance(lesson_id, str) or not lesson_id:
        abort(400, description="missing lesson id")
    _known_lesson_or_404(lesson_id)
    store = _store()
    if request.method == "POST":
        bm = store.add_bookmark(lesson_id, data.get("time", 0), data.get("label", ""))
        return jsonify({"status": "ok", "bookmark": bm})
    if request.method == "PATCH":
        ok = store.rename_bookmark(lesson_id, data.get("bookmarkId", ""), data.get("label", ""))
        return jsonify({"status": "ok" if ok else "not_found"}), (200 if ok else 404)
    ok = store.remove_bookmark(lesson_id, data.get("bookmarkId", ""))
    return jsonify({"status": "ok" if ok else "not_found"}), (200 if ok else 404)


# ---------------------------------------------------------------------------
# media serving (range-enabled)
# ---------------------------------------------------------------------------

def _guess_mime(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in MIME_BY_EXT:
        return MIME_BY_EXT[ext]
    return mimetypes.guess_type(path)[0] or "application/octet-stream"


@bp.route("/media/<path:lesson>")
@login_required
def media(lesson):
    lib = _lib()
    try:
        abs_path = lib.resolve(lesson)
    except NotFound:
        abort(404)
    if not os.path.isfile(abs_path):
        abort(404)
    return send_file(
        abs_path,
        mimetype=_guess_mime(abs_path),
        conditional=True,   # enables HTTP range / 206 partial content
        max_age=0,
    )


@bp.route("/caption/<path:cap>")
@login_required
def caption(cap):
    lib = _lib()
    if not cap.lower().endswith(".vtt"):
        abort(404)
    try:
        abs_path = lib.resolve(cap)
    except NotFound:
        abort(404)
    if not os.path.isfile(abs_path):
        abort(404)
    return send_file(abs_path, mimetype="text/vtt; charset=utf-8",
                    conditional=True, max_age=0)


@bp.route("/art/<path:art>")
@login_required
def art(art):
    lib = _lib()
    ext = os.path.splitext(art)[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        abort(404)
    try:
        abs_path = lib.resolve(art)
    except NotFound:
        abort(404)
    if not os.path.isfile(abs_path):
        abort(404)
    return send_file(abs_path, conditional=True, max_age=3600)
