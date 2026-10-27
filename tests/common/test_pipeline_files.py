"""Atomic replacement failures and streaming hashes retain the I/O contract."""

import hashlib
import io

import pytest

from pipelines.common.files import atomic_json, file_sha256
from pipelines.common.hashing import HashingReader


def test_failed_atomic_replace_preserves_existing_manifest(tmp_path, monkeypatch):
    target = tmp_path / "manifest.json"
    target.write_bytes(b"previous manifest")

    def fail_replace(source, destination):
        raise OSError("simulated rename failure")

    monkeypatch.setattr("pipelines.common.files.os.replace", fail_replace)
    with pytest.raises(OSError, match="rename failure"):
        atomic_json(target, {"status": "complete"}, ensure_ascii=False, indent=2)
    assert target.read_bytes() == b"previous manifest"
    assert target.with_suffix(".json.tmp").read_bytes() == b'{\n  "status": "complete"\n}'


def test_hashing_reader_keeps_binary_data_and_counts(tmp_path):
    raw = bytes(range(256)) * 8193
    reader = HashingReader(io.BytesIO(raw), enabled=True)
    assert io.BufferedReader(reader, buffer_size=113).read() == raw
    assert reader.bytes_read == len(raw)
    assert reader.hexdigest() == hashlib.sha256(raw).hexdigest()
    path = tmp_path / "binary"
    path.write_bytes(raw)
    assert file_sha256(path) == reader.hexdigest()
