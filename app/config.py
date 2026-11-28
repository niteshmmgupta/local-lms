"""Configuration and path resolution for Local LMS.

All filesystem roots can be overridden with environment variables so that
development, testing and demo runs never touch the real course library or the
real watch history.

Environment variables
---------------------
LMS_COURSES_DIR   Course root (where course folders live).
LMS_STATE_DIR     Writable state directory (progress db, secret key, backups).
LMS_CONFIG        Path to config.json (title + optional credentials).
LMS_SECRET_FILE   Path to the persistent per-installation secret key.
LMS_REQUIRE_OVERRIDE
                  When set to a truthy value, importing the app with the
                  *default* production course/state paths raises an error.
                  Tests set this so a misconfigured test can never read or
                  write production data.
LMS_HOST / LMS_PORT / LMS_DEBUG
                  Network binding for run.py. Defaults are loopback, off.
"""

from __future__ import annotations

import json
import os
import secrets
from dataclasses import dataclass

# The project root is the directory that contains this package.
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

# Production defaults (used only when no override is supplied).
DEFAULT_COURSES_DIR = os.path.join(BASE_DIR, "courses")
DEFAULT_STATE_DIR = BASE_DIR
DEFAULT_CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

_TRUTHY = {"1", "true", "yes", "on"}


def _truthy(value: str | None) -> bool:
    return bool(value) and value.strip().lower() in _TRUTHY


class ConfigError(RuntimeError):
    """Raised when configuration would be unsafe (e.g. production fallback)."""


@dataclass(frozen=True)
class Settings:
    courses_dir: str
    state_dir: str
    config_path: str
    secret_file: str
    title: str
    credentials: dict
    host: str
    port: int
    debug: bool

    @property
    def progress_file(self) -> str:
        return os.path.join(self.state_dir, "progress.json")


def _load_config_file(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data
    except (json.JSONDecodeError, OSError):
        # A broken config.json should not crash the whole app; fall back to
        # sensible defaults (anonymous, default title).
        pass
    return {}


def load_settings() -> Settings:
    courses_dir = os.path.abspath(
        os.environ.get("LMS_COURSES_DIR") or DEFAULT_COURSES_DIR
    )
    state_dir = os.path.abspath(
        os.environ.get("LMS_STATE_DIR") or DEFAULT_STATE_DIR
    )
    config_path = os.path.abspath(
        os.environ.get("LMS_CONFIG") or DEFAULT_CONFIG_PATH
    )

    if _truthy(os.environ.get("LMS_REQUIRE_OVERRIDE")):
        # Guard used by the test-suite and isolated demo launches: refuse to
        # run against the real library or the real state directory.
        if courses_dir == os.path.abspath(DEFAULT_COURSES_DIR):
            raise ConfigError(
                "LMS_REQUIRE_OVERRIDE is set but LMS_COURSES_DIR still points at "
                f"the production course root ({DEFAULT_COURSES_DIR}). Set "
                "LMS_COURSES_DIR to an isolated directory."
            )
        if state_dir == os.path.abspath(DEFAULT_STATE_DIR):
            raise ConfigError(
                "LMS_REQUIRE_OVERRIDE is set but LMS_STATE_DIR still points at "
                f"the production state directory ({DEFAULT_STATE_DIR}). Set "
                "LMS_STATE_DIR to an isolated directory."
            )

    os.makedirs(state_dir, exist_ok=True)

    config = _load_config_file(config_path)
    title = config.get("lms_title") or "My LMS"
    credentials = config.get("credentials") or {}

    secret_file = os.path.abspath(
        os.environ.get("LMS_SECRET_FILE") or os.path.join(state_dir, "secret_key")
    )

    host = os.environ.get("LMS_HOST", "127.0.0.1")
    try:
        port = int(os.environ.get("LMS_PORT", "5000"))
    except ValueError:
        port = 5000
    debug = _truthy(os.environ.get("LMS_DEBUG"))

    return Settings(
        courses_dir=courses_dir,
        state_dir=state_dir,
        config_path=config_path,
        secret_file=secret_file,
        title=title,
        credentials=credentials,
        host=host,
        port=port,
        debug=debug,
    )


def get_or_create_secret(secret_file: str) -> str:
    """Return a persistent per-installation secret key.

    The key lives outside source control (in the state directory by default)
    so sessions survive restarts without hard-coding a secret in the source.
    """
    try:
        if os.path.exists(secret_file):
            with open(secret_file, encoding="utf-8") as fh:
                value = fh.read().strip()
            if value:
                return value
    except OSError:
        pass

    value = secrets.token_hex(32)
    try:
        os.makedirs(os.path.dirname(secret_file), exist_ok=True)
        # Write with restrictive permissions where the platform supports it.
        fd = os.open(secret_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(value)
    except OSError:
        # If we cannot persist it we still return a usable key for this run.
        pass
    return value
