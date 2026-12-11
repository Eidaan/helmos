"""Domain errors. The API maps each to an HTTP status."""

from __future__ import annotations

from typing import Any


class HelmosError(Exception):
    status = 400
    code = "error"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class NotFound(HelmosError):
    status = 404
    code = "not_found"


class Forbidden(HelmosError):
    status = 403
    code = "forbidden"


class Unauthorized(HelmosError):
    status = 401
    code = "unauthorized"


class InvalidInput(HelmosError):
    status = 422
    code = "invalid_input"


class InvalidState(HelmosError):
    status = 409
    code = "invalid_state"


class UnknownCommand(HelmosError):
    status = 404
    code = "unknown_command"
