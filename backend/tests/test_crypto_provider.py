"""Envelope encryption (PRD-060; ARCH-015)."""

from __future__ import annotations

from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag

from app.crypto.provider import FileKEKProvider


def test_round_trip_and_random_nonce(crypto: FileKEKProvider) -> None:
    a = crypto.encrypt(b"phi", aad=b"row-1")
    b = crypto.encrypt(b"phi", aad=b"row-1")
    assert a != b
    assert crypto.decrypt(a, aad=b"row-1") == b"phi"


def test_aad_binds_ciphertext_to_its_row(crypto: FileKEKProvider) -> None:
    ct = crypto.encrypt(b"phi", aad=b"row-1")
    with pytest.raises(InvalidTag):
        crypto.decrypt(ct, aad=b"row-2")


def test_deterministic_hash_is_stable_and_keyed(tmp_path: Path) -> None:
    p1 = FileKEKProvider(str(tmp_path / "a.bin"))
    p2 = FileKEKProvider(str(tmp_path / "b.bin"))
    assert p1.deterministic_hash(b"DEID-1") == p1.deterministic_hash(b"DEID-1")
    assert p1.deterministic_hash(b"DEID-1") != p2.deterministic_hash(b"DEID-1")


def test_kek_file_is_created_0600(tmp_path: Path) -> None:
    path = tmp_path / "k.bin"
    FileKEKProvider(str(path))
    assert path.stat().st_mode & 0o777 == 0o600


def test_malformed_kek_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "bad.bin"
    path.write_bytes(b"short")
    with pytest.raises(RuntimeError, match="expected 32"):
        FileKEKProvider(str(path))
