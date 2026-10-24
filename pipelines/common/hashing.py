"""Hash a tar stream without reading the source a second time."""

import hashlib
import io
from typing import BinaryIO


class HashingReader(io.RawIOBase):
    """Bọc file đầu vào, tính sha256 và đếm byte trong lúc tarfile đọc (không đọc file thêm lần nữa)."""

    def __init__(self, raw: BinaryIO, enabled: bool) -> None:
        self._raw = raw
        self._hash = hashlib.sha256() if enabled else None
        self.bytes_read = 0

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: bytearray | memoryview) -> int:
        chunk = self._raw.read(len(buffer))
        n = len(chunk)
        buffer[:n] = chunk
        self.bytes_read += n
        if self._hash is not None and n:
            self._hash.update(chunk)
        return n

    def hexdigest(self) -> str | None:
        return self._hash.hexdigest() if self._hash is not None else None
