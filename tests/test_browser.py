"""Browser-driven acceptance tests (Playwright + headless Chromium).

Skipped automatically when Playwright or a usable Chromium is unavailable.
Each test runs against an isolated live server with throwaway course/state
directories.
"""

import json
import os
import threading
import urllib.parse
import urllib.request

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

from tests.fixtures import build_library, build_scale_course  # noqa: E402

WELCOME = "Python Basics/1. Introduction/1. Welcome.mp4"
OVERVIEW = "Python Basics/1. Introduction/2. Course Overview.mp4"


def q(path):
    return "/".join(urllib.parse.quote(p) for p in path.split("/"))


class Live:
    def __init__(self, app):
        self.srv = make_server("127.0.0.1", 0, app, threaded=True)
        self.port = self.srv.server_port
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def stop(self):
        self.srv.shutdown()
        self.thread.join(timeout=5)


@pytest.fixture(scope="module")
def dirs(tmp_path_factory):
    base = tmp_path_factory.mktemp("lms")
    courses = base / "courses"
    state = base / "state"
    courses.mkdir()
    state.mkdir()
    ids = build_library(str(courses))
    build_scale_course(str(courses), count=320)
    return {"courses": str(courses), "state": str(state), "ids": ids}


def make_app(dirs):
    os.environ["LMS_REQUIRE_OVERRIDE"] = "1"
    os.environ["LMS_COURSES_DIR"] = dirs["courses"]
    os.environ["LMS_STATE_DIR"] = dirs["state"]
    os.environ.pop("LMS_CONFIG", None)
    os.environ.pop("LMS_SECRET_FILE", None)
    from app import create_app
    from app.config import load_settings
    return create_app(load_settings())


@pytest.fixture(scope="module")
def browser():
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            yield b
            b.close()
    except Exception as e:  # pragma: no cover
        pytest.skip(f"Chromium unavailable: {e}")


@pytest.fixture
def server(dirs):
    live = Live(make_app(dirs))
    yield live
    live.stop()


def reset_state(dirs):
    for f in ("progress.json", "progress.json.lock", "progress.legacy-backup.json"):
        p = os.path.join(dirs["state"], f)
        if os.path.exists(p):
            os.remove(p)


def wait_ready(page):
    page.wait_for_function(
        "() => { var v=document.getElementById('video'); return v && v.readyState >= 1; }",
        timeout=10000)


def lesson_progress(base, lid):
    with urllib.request.urlopen(f"{base}/api/lesson/{q(lid)}") as r:
        return json.load(r).get("progress") or {}


# --------------------------------------------------------------------------

def test_resume_end_to_end_and_after_restart(dirs, browser, server):
    reset_state(dirs)
    ctx = browser.new_context(viewport={"width": 1280, "height": 720})
    page = ctx.new_page()
    page.goto(f"{server.url}/course/{q('Python Basics')}?lesson={urllib.parse.quote(WELCOME)}",
              wait_until="networkidle")
    wait_ready(page)
    page.evaluate("""async () => {
        var v=document.getElementById('video'); v.muted=true;
        try{ await v.play(); }catch(e){}
        v.currentTime=12.2; await new Promise(r=>setTimeout(r,400)); v.pause();
        await new Promise(r=>setTimeout(r,600));
    }""")
    pos = lesson_progress(server.url, WELCOME).get("position")
    assert pos is not None and abs(pos - 12.2) < 2.0

    # resume via library continue card
    page.goto(f"{server.url}/", wait_until="networkidle")
    page.click(".continue-card")
    page.wait_for_load_state("networkidle")
    wait_ready(page)
    page.wait_for_function("() => document.getElementById('video').currentTime > 10", timeout=6000)
    ct = page.evaluate("document.getElementById('video').currentTime")
    assert abs(ct - 12.2) < 2.0
    ctx.close()

    # --- restart Flask against the SAME state, resume again ---
    server.stop()
    live2 = Live(make_app(dirs))
    try:
        ctx = browser.new_context(viewport={"width": 1280, "height": 720})
        page = ctx.new_page()
        page.goto(f"{live2.url}/course/{q('Python Basics')}?lesson={urllib.parse.quote(WELCOME)}",
                  wait_until="networkidle")
        wait_ready(page)
        page.wait_for_function("() => document.getElementById('video').currentTime > 10", timeout=6000)
        ct2 = page.evaluate("document.getElementById('video').currentTime")
        assert abs(ct2 - 12.2) < 2.0
        ctx.close()
    finally:
        live2.stop()


def test_unplayed_lesson_stays_unstarted(dirs, browser, server):
    reset_state(dirs)
    ctx = browser.new_context()
    page = ctx.new_page()
    page.goto(f"{server.url}/course/{q('Python Basics')}?lesson={urllib.parse.quote(OVERVIEW)}",
              wait_until="networkidle")
    wait_ready(page)
    page.wait_for_timeout(800)  # sit, never play
    page.goto(f"{server.url}/", wait_until="networkidle")
    assert not lesson_progress(server.url, OVERVIEW).get("started")
    ctx.close()


def test_complete_replay_incomplete_lifecycle(dirs, browser, server):
    reset_state(dirs)
    ctx = browser.new_context(viewport={"width": 1280, "height": 720})
    page = ctx.new_page()
    page.goto(f"{server.url}/course/{q('Python Basics')}?lesson={urllib.parse.quote(OVERVIEW)}",
              wait_until="networkidle")
    wait_ready(page)
    # mark complete
    page.click("#complete-btn")
    page.wait_for_timeout(400)
    assert lesson_progress(server.url, OVERVIEW).get("completed") is True
    # outline shows completed state
    assert page.locator(f'.lesson-item[data-lesson-id="{OVERVIEW}"]').get_attribute("class").find("completed") >= 0
    # replay from start keeps completed
    page.evaluate("""async () => { var v=document.getElementById('video'); v.muted=true; await v.play(); await new Promise(r=>setTimeout(r,300)); }""")
    assert lesson_progress(server.url, OVERVIEW).get("completed") is True
    # mark incomplete
    page.click("#complete-btn")
    page.wait_for_timeout(400)
    assert lesson_progress(server.url, OVERVIEW).get("completed") is False
    ctx.close()


def test_offline_no_external_requests(dirs, browser, server):
    reset_state(dirs)
    ctx = browser.new_context(viewport={"width": 1280, "height": 720})
    external = []

    def route(r):
        host = urllib.parse.urlparse(r.request.url).hostname
        if host not in ("127.0.0.1", "localhost"):
            external.append(r.request.url)
            r.abort()
        else:
            r.continue_()

    ctx.route("**/*", route)
    page = ctx.new_page()
    page.goto(f"{server.url}/", wait_until="networkidle")
    page.goto(f"{server.url}/course/{q('Python Basics')}?lesson={urllib.parse.quote(WELCOME)}",
              wait_until="networkidle")
    wait_ready(page)
    page.evaluate("""async () => { var v=document.getElementById('video'); v.muted=true; await v.play(); v.currentTime=4; await new Promise(r=>setTimeout(r,300)); }""")
    # enable captions
    page.keyboard.press("c")
    page.wait_for_timeout(300)
    assert external == [], f"external requests: {external}"
    ctx.close()


def test_scale_course_cheap_load(dirs, browser, server):
    reset_state(dirs)
    ctx = browser.new_context(viewport={"width": 1280, "height": 720})
    media_requests = []
    page = ctx.new_page()
    page.on("request", lambda r: media_requests.append(r.url) if "/media/" in r.url else None)
    page.goto(f"{server.url}/course/{q('Mega Course')}", wait_until="networkidle")
    wait_ready(page)
    page.wait_for_timeout(500)
    # Lazy outline: only the current lesson's section is built up front, so the
    # initial DOM holds far fewer than all 320 lessons (this is the speed win).
    initial = page.locator(".lesson-item").count()
    assert 0 < initial < 320, f"expected a partial outline, got {initial}"
    # ...but all 8 sections are present and the whole course is reachable.
    assert page.locator(".tree-section").count() == 8
    page.fill("#outline-search", "Lesson 2")        # search builds the full tree
    page.wait_for_timeout(300)
    assert page.locator(".lesson-item").count() == 320
    # opening the course must NOT fetch hundreds of media files
    assert len(media_requests) <= 3, f"media requests={len(media_requests)}"
    ctx.close()


@pytest.mark.parametrize("w,h", [(1440, 900), (1280, 720), (390, 844)])
def test_no_horizontal_overflow(dirs, browser, server, w, h):
    ctx = browser.new_context(viewport={"width": w, "height": h})
    page = ctx.new_page()
    page.goto(f"{server.url}/", wait_until="networkidle")
    overflow = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    assert overflow <= 1, f"library overflow {overflow}px at {w}x{h}"
    page.goto(f"{server.url}/course/{q('Python Basics')}", wait_until="networkidle")
    wait_ready(page)
    overflow = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    assert overflow <= 1, f"player overflow {overflow}px at {w}x{h}"
    ctx.close()
