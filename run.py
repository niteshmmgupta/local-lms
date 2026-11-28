"""Entry point for Local LMS.

Defaults to loopback (127.0.0.1) with debug OFF. To expose the app on your LAN
set LMS_HOST=0.0.0.0 explicitly (see the README's network section).
"""

from app import app
from app.config import load_settings

if __name__ == "__main__":
    s = load_settings()
    app.run(host=s.host, port=s.port, debug=s.debug, threaded=True)
