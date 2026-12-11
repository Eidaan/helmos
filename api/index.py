"""Vercel Python function serving the Helmos API at /api/*.

The backend package lives in ``backend/``; it is put on the import path here, and the app is
built by the same factory ``uvicorn helmos.api.app:app`` uses. Packs, eval suites and
migrations are found from the package's own location (``helmos.config.REPO_ROOT``).
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from helmos.api.app import app  # noqa: E402

__all__ = ["app"]
