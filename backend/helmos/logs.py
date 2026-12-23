"""Log lines a machine can read and that name nobody.

One JSON object per line, each with the id of the request it belongs to. Every message and every
error goes through the same masking the agents use, so an email address, phone, PAN, GSTIN or
account number that slips into one is replaced before it is written.
"""

from __future__ import annotations

import json
import logging
import sys
import traceback
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

import indimask

request_id: ContextVar[str | None] = ContextVar("helmos_request_id", default=None)
FIELDS = ("method", "path", "status", "ms", "job", "company")
_HANDLER = "helmos-json"


def scrub(message: str) -> str:
    try:
        return indimask.mask(message).text
    except Exception:  # never lose a log line to the masking, and never write it unmasked
        return "[message withheld: it could not be masked]"


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "at": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": scrub(record.getMessage()),
        }
        if rid := request_id.get():
            out["request_id"] = rid
        for k in FIELDS:
            if (v := getattr(record, k, None)) is not None:
                out[k] = v
        if record.exc_info and record.exc_info[1] is not None:
            exc = record.exc_info[1]
            out["error"] = type(exc).__name__
            # Where it happened, without the values: SQL errors repeat the row they failed on.
            out["trace"] = [
                f"{f.filename.rsplit('/helmos/', 1)[-1]}:{f.lineno} {f.name}"
                for f in traceback.extract_tb(exc.__traceback__)
            ][-12:]
        return json.dumps(out, ensure_ascii=False, default=str)


def configure(level: int = logging.INFO) -> None:
    """Send everything to stderr as JSON. Safe to call twice."""
    root = logging.getLogger()
    if any(h.get_name() == _HANDLER for h in root.handlers):
        return
    h = logging.StreamHandler(sys.stderr)
    h.set_name(_HANDLER)
    h.setFormatter(JsonFormatter())
    root.handlers = [h]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error"):
        lg = logging.getLogger(name)
        lg.handlers, lg.propagate = [], True
    # uvicorn's own access lines hold the visitor's address and the whole query; ours do not.
    logging.getLogger("uvicorn.access").disabled = True
    logging.getLogger("httpx").setLevel(logging.WARNING)
