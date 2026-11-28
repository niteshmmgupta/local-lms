"""Shared pytest fixtures.

Every test runs against throwaway course and state directories with
``LMS_REQUIRE_OVERRIDE=1`` so a misconfigured test can never read or write the
real library or watch history.
"""

import json
import os

import pytest

from tests.fixtures import build_library


class Harness:
    def __init__(self, app, ids, courses_dir, state_dir, config_path):
        self.app = app
        self.client = app.test_client()
        self.ids = ids
        self.courses_dir = courses_dir
        self.state_dir = state_dir
        self.config_path = config_path
        self.progress_file = os.path.join(state_dir, "progress.json")

    def login(self, username, password):
        # fetch csrf from a GET first
        self.client.get("/login")
        with self.client.session_transaction() as s:
            token = s.get("csrf")
            if not token:
                s["csrf"] = token = "testtoken"
        return self.client.post(
            "/login",
            data={"username": username, "password": password, "csrf_token": token},
            follow_redirects=False,
        )

    def csrf(self):
        with self.client.session_transaction() as s:
            token = s.get("csrf")
            if not token:
                s["csrf"] = token = "testtoken"
            return token

    def api_post(self, path, payload):
        return self.client.post(
            path, data=json.dumps(payload),
            headers={"Content-Type": "application/json", "X-CSRF-Token": self.csrf()},
        )


@pytest.fixture
def make_lms(tmp_path, monkeypatch):
    def _make(credentials=None, build=True, config=None):
        courses = tmp_path / "courses"
        state = tmp_path / "state"
        courses.mkdir(exist_ok=True)
        state.mkdir(exist_ok=True)
        cfg_path = tmp_path / "config.json"
        cfg = {"lms_title": "Test LMS"}
        if credentials is not None:
            cfg["credentials"] = credentials
        if config:
            cfg.update(config)
        cfg_path.write_text(json.dumps(cfg))

        ids = build_library(str(courses)) if build else {}

        monkeypatch.setenv("LMS_REQUIRE_OVERRIDE", "1")
        monkeypatch.setenv("LMS_COURSES_DIR", str(courses))
        monkeypatch.setenv("LMS_STATE_DIR", str(state))
        monkeypatch.setenv("LMS_CONFIG", str(cfg_path))
        monkeypatch.delenv("LMS_SECRET_FILE", raising=False)

        from app import create_app
        from app.config import load_settings
        app = create_app(load_settings())
        app.config.update(TESTING=True)
        return Harness(app, ids, str(courses), str(state), str(cfg_path))

    return _make


@pytest.fixture
def lms(make_lms):
    return make_lms()
