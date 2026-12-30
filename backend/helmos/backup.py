"""Encrypted backups: one file that holds the database dump and the keys needed to read it.

The dump itself comes from ``pg_dump`` on standard input, so nothing unencrypted touches a disk.
``deploy/lightsail/backup.sh`` and ``restore.sh`` run these steps; this module knows the file format
and how to put a file into an S3 (or S3-compatible) bucket.

The format: ``HELMOSB1``, a random salt, then frames of ``length | ciphertext``. Each frame is sealed
with AES-256-GCM under a key made from ``HELMOS_BACKUP_KEY`` and that salt; its nonce holds its number
and whether it is the last one, so a frame that is changed, moved or missing is noticed. The first
frame is a JSON header, the last one a JSON trailer.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import struct
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, BinaryIO
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"HELMOSB1"
CHUNK = 1024 * 1024
KEY_NAMES = ("HELMOS_SECRET_KEY", "HELMOS_DATA_KEY")
PG_DUMP_MAGIC = b"PGDMP"


class BackupError(RuntimeError):
    pass


class BucketBusy(BackupError):
    """The bucket could not answer just now (5xx, or no connection). S3 asks callers to try again."""


TRIES = 5
_pause = time.sleep


def _again[T](call: Callable[[], T]) -> T:
    """Do it up to ``TRIES`` times, with longer pauses, while the bucket is busy."""
    for n in range(1, TRIES):
        try:
            return call()
        except (BucketBusy, httpx.TransportError):
            _pause(2**n)
    return call()


def _cipher(key: str, salt: bytes) -> AESGCM:
    if len(key) < 32:
        raise BackupError("HELMOS_BACKUP_KEY is missing or too short; setup.sh makes one")
    return AESGCM(HKDF(algorithm=SHA256(), length=32, salt=salt, info=b"helmos backup v1").derive(key.encode()))


def _nonce(n: int, last: bool) -> bytes:
    return struct.pack(">BxxxQ", 1 if last else 0, n)


def seal(src: BinaryIO, dst: BinaryIO, key: str, header: dict[str, Any], trailer: Callable[[], dict[str, Any]]) -> int:
    """Encrypt ``src`` into ``dst``. Returns how many bytes the dump had."""
    salt = os.urandom(16)
    c = _cipher(key, salt)
    n = total = 0

    def frame(data: bytes, last: bool = False) -> None:
        nonlocal n
        body = c.encrypt(_nonce(n, last), data, MAGIC)
        dst.write(struct.pack(">I", len(body)) + body)
        n += 1

    dst.write(MAGIC + salt)
    frame(json.dumps(header).encode())
    while chunk := src.read(CHUNK):
        if total == 0 and not chunk.startswith(PG_DUMP_MAGIC):
            raise BackupError("the database dump is not one: pg_dump failed")
        total += len(chunk)
        frame(chunk)
    if total == 0:
        raise BackupError("the database dump is empty: pg_dump failed")
    frame(json.dumps(trailer() | {"dump_bytes": total}).encode(), last=True)
    dst.flush()
    return total


def _exactly(src: BinaryIO, n: int) -> bytes:
    out = b""
    while len(out) < n:
        part = src.read(n - len(out))
        if not part:
            break
        out += part
    return out


def frames(src: BinaryIO, key: str) -> Iterator[bytes]:
    """Every frame, opened: the header, the dump in pieces, the trailer. Raises when the file was cut
    short, changed, or sealed with another key."""
    if _exactly(src, len(MAGIC)) != MAGIC:
        raise BackupError("this is not a Helmos backup file")
    c = _cipher(key, _exactly(src, 16))
    head = _exactly(src, 4)
    n = 0
    while True:
        if len(head) < 4:
            raise BackupError("the backup file is cut short")
        size = struct.unpack(">I", head)[0]
        if size > CHUNK * 2:
            raise BackupError("the backup file is damaged")
        body = _exactly(src, size)
        head = _exactly(src, 4)
        last = not head
        try:
            yield c.decrypt(_nonce(n, last), body, MAGIC)
        except InvalidTag as exc:
            raise BackupError(
                "wrong HELMOS_BACKUP_KEY, or the file was changed"
                if n == 0
                else "the backup file is damaged or cut short"
            ) from exc
        if last:
            return
        n += 1


def header_of(src: BinaryIO, key: str) -> dict[str, Any]:
    return json.loads(next(frames(src, key)))


def unseal(src: BinaryIO, key: str, dst: BinaryIO | None = None) -> dict[str, Any]:
    """Check the whole file and write the dump to ``dst``. Returns the header and trailer together,
    without the keys. Trust what was written only once this has returned."""
    it = frames(src, key)
    info = json.loads(next(it))
    held: bytes | None = None
    for f in it:
        if held is not None and dst is not None:
            dst.write(held)
        held = f
    if held is None:
        raise BackupError("the backup file is cut short")
    if dst is not None:
        dst.flush()
    info.pop("keys", None)
    return info | json.loads(held)


def keys_in(src: BinaryIO, key: str) -> dict[str, str]:
    return {k: v for k, v in header_of(src, key).get("keys", {}).items() if k in KEY_NAMES and v}


# ------------------------------------------------------------------ the bucket


@dataclass(frozen=True)
class Bucket:
    """The three calls a backup needs, signed the way S3 asks (AWS Signature Version 4)."""

    name: str
    region: str
    key_id: str
    secret: str
    endpoint: str = ""  # empty: AWS itself; else an S3-compatible service, such as MinIO
    prefix: str = "helmos/"

    @classmethod
    def from_env(cls) -> Bucket | None:
        def env(k: str) -> str:
            return os.environ.get(f"HELMOS_BACKUP_S3_{k}", "").strip()

        if not env("BUCKET"):
            return None
        if not (env("KEY_ID") and env("SECRET")):
            raise BackupError("the backup bucket has no access key; run backup.sh --connect-s3")
        return cls(
            env("BUCKET"), env("REGION") or "ap-south-1", env("KEY_ID"), env("SECRET"), env("ENDPOINT").rstrip("/")
        )

    def _url(self, key: str) -> str:
        path = quote(key, safe="/-_.~")
        if self.endpoint:
            return f"{self.endpoint}/{self.name}/{path}"
        return f"https://{self.name}.s3.{self.region}.amazonaws.com/{path}"

    def headers(
        self, method: str, url: str, body_sha256: str, extra: dict[str, str] | None = None, now: datetime | None = None
    ) -> dict[str, str]:
        u = urlsplit(url)
        at = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
        h = {"host": u.netloc, "x-amz-content-sha256": body_sha256, "x-amz-date": at} | (extra or {})
        names = ";".join(sorted(h))
        lines = "".join(f"{k}:{h[k]}\n" for k in sorted(h))
        request = "\n".join([method, u.path or "/", u.query, lines, names, body_sha256])
        scope = f"{at[:8]}/{self.region}/s3/aws4_request"
        to_sign = "\n".join(["AWS4-HMAC-SHA256", at, scope, hashlib.sha256(request.encode()).hexdigest()])
        k = b"AWS4" + self.secret.encode()
        for part in (at[:8], self.region, "s3", "aws4_request"):
            k = hmac.new(k, part.encode(), hashlib.sha256).digest()
        sig = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
        h["authorization"] = (
            f"AWS4-HMAC-SHA256 Credential={self.key_id}/{scope}, SignedHeaders={names}, Signature={sig}"
        )
        return h

    @staticmethod
    def _ok(r: httpx.Response) -> httpx.Response:
        if r.is_success:
            return r
        r.read()
        code = ""
        with contextlib.suppress(ElementTree.ParseError):
            code = ElementTree.fromstring(r.text).findtext("Code") or ""  # noqa: S314  (the bucket's own answer)
        kind = BucketBusy if r.status_code >= 500 or r.status_code == 429 else BackupError
        raise kind(f"the backup bucket answered {r.status_code} {code}".strip())

    def put(self, name: str, src: BinaryIO, size: int, sha256: str) -> None:
        """Send a file of ``size`` bytes. The bucket refuses it when its content doesn't match ``sha256``.
        Not tried again here, since ``src`` has been read by then: backup.sh does that."""
        url = self._url(self.prefix + name)
        left = size

        def body() -> Iterator[bytes]:
            nonlocal left
            while left > 0 and (part := src.read(min(CHUNK, left))):
                left -= len(part)
                yield part

        h = self.headers("PUT", url, sha256, {"content-length": str(size)})
        with httpx.Client(timeout=httpx.Timeout(60, write=300, read=300)) as c:
            self._ok(c.put(url, content=body(), headers=h))

    def get(self, name: str, dst: BinaryIO) -> None:
        url = self._url(self.prefix + name)
        started = False

        def fetch() -> None:
            nonlocal started
            h = self.headers("GET", url, hashlib.sha256(b"").hexdigest())
            with httpx.stream("GET", url, headers=h, timeout=300) as r:
                try:
                    for part in self._ok(r).iter_bytes(CHUNK):
                        started = True
                        dst.write(part)
                except httpx.TransportError as exc:
                    if started:  # half of it is written, so starting over would spoil the file
                        raise BackupError("the connection to the backup bucket broke off") from exc
                    raise

        _again(fetch)
        dst.flush()

    def _page(self, url: str) -> str:
        empty = hashlib.sha256(b"").hexdigest()
        return _again(lambda: self._ok(httpx.get(url, headers=self.headers("GET", url, empty), timeout=60)).text)

    def names(self) -> list[str]:
        """The backups in the bucket, oldest first (their names start with the time)."""
        out: list[str] = []
        after = ""
        while True:
            q = {"list-type": "2", "prefix": self.prefix} | ({"start-after": after} if after else {})
            query = "&".join(f"{k}={quote(v, safe='-_.~')}" for k, v in sorted(q.items()))
            url = f"{self._url('')}?{query}"
            root = ElementTree.fromstring(self._page(url))  # noqa: S314  (the bucket's own answer)
            keys = [e.text or "" for e in root.iter() if e.tag.endswith("}Key") or e.tag == "Key"]
            out += [k.removeprefix(self.prefix) for k in keys]
            more = next((e.text for e in root.iter() if e.tag.endswith("IsTruncated")), "false") == "true"
            if not more or not keys:
                return sorted(n for n in out if n.endswith(".hbk"))
            after = keys[-1]
