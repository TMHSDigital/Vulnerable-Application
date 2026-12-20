"""Share links for saved reports: the report id and its owner, encrypted with the service key."""
from __future__ import annotations

import base64
import binascii
import json
import logging
import os

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

log = logging.getLogger(__name__)

BLOCK = 16


class InvalidLink(Exception):
    """The link does not name a report."""


class DamagedLink(InvalidLink):
    """The link could not be decoded."""


def _load_key() -> bytes:
    try:
        key = bytes.fromhex(os.environ.get("SHARE_KEY", ""))
    except ValueError:
        key = b""
    if len(key) not in (16, 24, 32):
        log.warning("SHARE_KEY is not set; share links will not survive a restart")
        key = os.urandom(16)
    return key


_KEY = _load_key()


def _cipher(iv: bytes) -> Cipher:
    return Cipher(algorithms.AES(_KEY), modes.CBC(iv))


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _decode(token: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
    except (binascii.Error, ValueError) as exc:
        raise InvalidLink from exc


def issue(report_id: int, owner: str) -> str:
    iv = os.urandom(BLOCK)
    padder = padding.PKCS7(BLOCK * 8).padder()
    data = padder.update(json.dumps({"id": report_id, "owner": owner}).encode()) + padder.finalize()
    encryptor = _cipher(iv).encryptor()
    return _encode(iv + encryptor.update(data) + encryptor.finalize())


def open_link(token: str) -> tuple[int, str]:
    raw = _decode(token)
    if len(raw) < 2 * BLOCK or len(raw) % BLOCK:
        raise InvalidLink
    decryptor = _cipher(raw[:BLOCK]).decryptor()
    data = decryptor.update(raw[BLOCK:]) + decryptor.finalize()
    unpadder = padding.PKCS7(BLOCK * 8).unpadder()
    try:
        data = unpadder.update(data) + unpadder.finalize()
    except ValueError as exc:
        raise DamagedLink from exc
    try:
        claims = json.loads(data.decode("utf-8"))
        return int(claims["id"]), str(claims["owner"])
    except (UnicodeDecodeError, ValueError, KeyError, TypeError) as exc:
        raise InvalidLink from exc
