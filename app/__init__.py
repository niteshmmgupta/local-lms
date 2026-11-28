"""Local LMS — a lightweight, offline-first course player.

This package exposes a module-level ``app`` (so the historical ``from app
import app`` entry point in ``run.py`` keeps working) built by an application
factory.  All filesystem roots are resolved from the environment via
:mod:`app.config`, so development, tests and the isolated demo never touch the
real course library or watch history.
"""

from __future__ import annotations

import os

from flask import Flask

from .config import Settings, get_or_create_secret, load_settings
from .library import Library, NotFound
from .routes import bp
from .store import ProgressStore


def create_app(settings: Settings | None = None) -> Flask:
    settings = settings or load_settings()

    app = Flask(__name__)
    app.secret_key = get_or_create_secret(settings.secret_file)
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,  # JSON bodies are tiny
        JSON_SORT_KEYS=False,
    )

    library = Library(
        settings.courses_dir,
        cache_path=os.path.join(settings.state_dir, "catalog-cache.json"),
    )

    def _exists(lesson_id: str) -> bool:
        try:
            library.resolve(lesson_id)
            return True
        except NotFound:
            return False

    store = ProgressStore(settings.progress_file, exists=_exists)

    app.extensions["lms"] = {
        "settings": settings,
        "library": library,
        "store": store,
    }

    app.register_blueprint(bp)
    return app


# Backwards-compatible module-level application object, created lazily.
#
# ``run.py`` does ``from app import app``; that access triggers construction
# here.  Importing a *submodule* (e.g. ``from app.config import ...`` during
# test collection) runs this package's ``__init__`` but does NOT touch ``app``,
# so it never constructs the application against production paths or writes any
# state.  This keeps imports side-effect free.
_app = None


def __getattr__(name):
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
