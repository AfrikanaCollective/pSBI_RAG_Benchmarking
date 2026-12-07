"""CryptoProvider: AES-256-GCM envelope encryption (ARCH-015; PRD-060).

`get_crypto()` returns a provider bound to the key-encryption key (KEK) from
`SECRETS_BACKEND`. The `file` backend loads (or creates, 0600) a local
32-byte KEK and logs a loud "DEV KEY" warning.

- `encrypt` / `decrypt`: a fresh 12-byte nonce per call, stored as
  `nonce || ciphertext_with_tag`. `aad` binds a ciphertext to its row so blobs
  cannot be swapped between rows undetected.
- `deterministic_hash`: HMAC-SHA256 with a key derived from the KEK by HKDF
  (domain-separated from the AEAD key). Used only as a lookup index on an
  always-encrypted identifier (e.g. `patient.mrn_hash`) and for payload
  change detection; never decrypted from.

Ported from Hospital_RAG_Platform `app/crypto/provider.py` (HKDF info label
renamed for this project).
"""

from __future__ import annotations

import hmac
import os
import stat
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import get_settings
from app.logging import get_logger

logger = get_logger(__name__)

_KEY_LEN = 32  # AES-256
_NONCE_LEN = 12  # 96-bit GCM nonce
_HKDF_INFO_LOOKUP_HMAC = b"psbi-rag:lookup-hmac:v1"


class CryptoProvider(Protocol):
    def encrypt(self, plaintext: bytes, *, aad: bytes | None = None) -> bytes: ...
    def decrypt(self, ciphertext: bytes, *, aad: bytes | None = None) -> bytes: ...
    def deterministic_hash(self, data: bytes) -> str: ...


class FileKEKProvider:
    def __init__(self, kek_path: str) -> None:
        self.kek_path = kek_path
        logger.warning("dev_kek_in_use", kek_path=kek_path, note="DEV KEY - not for production")
        self._kek = self._load_or_create_kek(kek_path)
        self._aesgcm = AESGCM(self._kek)
        self._lookup_hmac_key = HKDF(
            algorithm=hashes.SHA256(), length=_KEY_LEN, salt=None, info=_HKDF_INFO_LOOKUP_HMAC
        ).derive(self._kek)

    @staticmethod
    def _load_or_create_kek(path: str) -> bytes:
        p = Path(path)
        if p.exists():
            key = p.read_bytes()
            if len(key) != _KEY_LEN:
                raise RuntimeError(
                    f"KEK file {path!r} is {len(key)} bytes, expected {_KEY_LEN}; refusing it."
                )
            return key
        p.parent.mkdir(parents=True, exist_ok=True)
        key = os.urandom(_KEY_LEN)
        p.write_bytes(key)
        p.chmod(stat.S_IRUSR | stat.S_IWUSR)
        logger.warning("dev_kek_generated", kek_path=path)
        return key

    def encrypt(self, plaintext: bytes, *, aad: bytes | None = None) -> bytes:
        nonce = os.urandom(_NONCE_LEN)
        return nonce + self._aesgcm.encrypt(nonce, plaintext, aad)

    def decrypt(self, ciphertext: bytes, *, aad: bytes | None = None) -> bytes:
        if len(ciphertext) < _NONCE_LEN:
            raise ValueError("ciphertext too short to contain a nonce")
        return self._aesgcm.decrypt(ciphertext[:_NONCE_LEN], ciphertext[_NONCE_LEN:], aad)

    def deterministic_hash(self, data: bytes) -> str:
        return hmac.new(self._lookup_hmac_key, data, "sha256").hexdigest()


@lru_cache
def _file_provider(path: str) -> FileKEKProvider:
    return FileKEKProvider(path)


def get_crypto() -> CryptoProvider:
    s = get_settings()
    if s.secrets_backend == "file":
        return _file_provider(s.crypto_kek_file)
    raise NotImplementedError(f"SECRETS_BACKEND={s.secrets_backend!r} is not implemented yet")
