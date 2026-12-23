"""Encryption of bank details and personal numbers before they reach the database.

A value is sealed with AES-256-GCM and stored as ``enc:v1:<key id>:<base64>``. The key id lets
several keys live side by side, so a key can be changed without losing old values: the first key
seals, any of them opens.

Keys come from ``HELMOS_DATA_KEY`` (one or more, comma separated, newest first). The key derived
from ``HELMOS_SECRET_KEY`` is always kept last, so an installation that never set a data key still
encrypts, and one that sets it later can still read what it wrote before. Run ``helmos migrate``
(or restart) after adding a key: existing values are sealed again with the new one.
"""

from __future__ import annotations

import base64
import hashlib
import os
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator

from ..config import get_settings

PREFIX = "enc:v1:"
_AAD = b"helmos:field:v1"


class SealError(RuntimeError):
    """A stored value cannot be opened with any key this installation holds."""


@dataclass(frozen=True)
class Key:
    id: str
    raw: bytes


def _derive(secret: str, info: bytes) -> Key:
    raw = HKDF(algorithm=SHA256(), length=32, salt=None, info=info).derive(secret.encode())
    return Key(hashlib.sha256(raw).hexdigest()[:8], raw)


def keyring() -> list[Key]:
    """Newest first: the first one seals."""
    s = get_settings()
    keys = [_derive(k, b"helmos data key") for k in s.data_keys]
    keys.append(_derive(s.secret_key, b"helmos data key from the token key"))
    return keys


def is_sealed(value: str | None) -> bool:
    return bool(value) and str(value).startswith(PREFIX)


def seal(value: str) -> str:
    key = keyring()[0]
    nonce = os.urandom(12)
    ct = AESGCM(key.raw).encrypt(nonce, value.encode(), _AAD)
    return f"{PREFIX}{key.id}:{base64.urlsafe_b64encode(nonce + ct).decode()}"


def unseal(value: str) -> str:
    """The plain value. Something that was never sealed (written before this existed) is returned as it is."""
    if not is_sealed(value):
        return value
    kid, _, body = value[len(PREFIX) :].partition(":")
    blob = base64.urlsafe_b64decode(body)
    for key in keyring():
        if key.id != kid:
            continue
        try:
            return AESGCM(key.raw).decrypt(blob[:12], blob[12:], _AAD).decode()
        except InvalidTag as exc:
            raise SealError("a stored value was changed or damaged and cannot be opened") from exc
    raise SealError(f"no key opens this value (sealed with key {kid}); put that key back in HELMOS_DATA_KEY")


def sealed_with_current(value: str) -> bool:
    return value.startswith(f"{PREFIX}{keyring()[0].id}:")


class Sealed(TypeDecorator[str]):
    """A text column whose values are encrypted in the database and plain in Python. It cannot be
    searched or compared in SQL, on purpose."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: str | None, dialect: object) -> str | None:
        return None if value is None else seal(value)

    def process_result_value(self, value: str | None, dialect: object) -> str | None:
        return None if value is None else unseal(value)
