"""Bounded binary artifacts. Names supplied by devices never become storage paths."""
from __future__ import annotations

import hashlib
import sqlite3
import struct
import threading
import uuid
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

MAX_IMAGE_BYTES = 256 * 1024
MAX_PIXELS = 1024 * 1024


@dataclass(frozen=True)
class ArtifactReference:
    artifact_id: str
    job_id: str
    media_type: str
    byte_size: int

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value, dict) or set(value) != set(cls.__dataclass_fields__):
            raise ValueError('Invalid artifact reference')
        if (any(not isinstance(value[k], str) or not value[k] for k in ('artifact_id', 'job_id', 'media_type'))
                or type(value['byte_size']) is not int or not 0 < value['byte_size'] <= MAX_IMAGE_BYTES):
            raise ValueError('Invalid artifact reference')
        return cls(**value)


def validate_png(data: bytes, media_type: str):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_IMAGE_BYTES:
        raise ValueError('Image payload exceeds the bounded byte limit or is empty')
    if media_type != 'image/png' or data[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError('Expected a PNG image')
    pos, header, ended, idat, idat_closed = 8, None, False, bytearray(), False
    saw_idat = False
    saw_palette = False
    while pos < len(data):
        if pos + 12 > len(data):
            raise ValueError('Truncated PNG chunk')
        size, kind = struct.unpack('>I4s', data[pos:pos + 8])
        if size > MAX_IMAGE_BYTES or pos + size + 12 > len(data):
            raise ValueError('Invalid PNG chunk length')
        payload = data[pos + 8:pos + 8 + size]
        crc = struct.unpack('>I', data[pos + 8 + size:pos + 12 + size])[0]
        if any(not (65 <= c <= 90 or 97 <= c <= 122) for c in kind) or kind[2] & 32:
            raise ValueError('Invalid PNG chunk type')
        if zlib.crc32(kind + payload) & 0xffffffff != crc:
            raise ValueError('PNG checksum mismatch')
        if header is None:
            if kind != b'IHDR' or size != 13:
                raise ValueError('PNG must start with IHDR')
            width, height, depth, color, compression, filtering, interlace = struct.unpack('>IIBBBBB', payload)
            if (not 0 < width <= 1024 or not 0 < height <= 1024 or width * height > MAX_PIXELS
                    or depth != 8 or color not in (0, 2, 4, 6)
                    or compression or filtering or interlace):
                raise ValueError('Unsupported or oversized PNG dimensions/encoding')
            header = (width, height, color)
        elif kind == b'IHDR':
            raise ValueError('Duplicate PNG header')
        elif kind == b'PLTE':
            if saw_palette or saw_idat or header[2] in (0, 4) or not 0 < size <= 768 or size % 3:
                raise ValueError('Invalid PNG palette')
            saw_palette = True
        elif kind == b'IDAT':
            if idat_closed:
                raise ValueError('Non-contiguous PNG image chunks')
            idat.extend(payload)
            saw_idat = True
        elif kind == b'IEND':
            if size or not saw_idat or pos + 12 != len(data):
                raise ValueError('Invalid PNG end')
            ended = True
        else:
            if saw_idat:
                idat_closed = True
            # Ancillary metadata is ignored; unknown critical chunks are refused.
            if not kind[0] & 32 and kind != b'PLTE':
                raise ValueError('Unsupported PNG critical chunk')
        pos += size + 12
    if not ended or header is None:
        raise ValueError('Incomplete PNG')
    width, height, color = header
    stride = width * {0: 1, 2: 3, 4: 2, 6: 4}[color] + 1
    expected = stride * height
    try:
        decoder = zlib.decompressobj()
        pixels = decoder.decompress(bytes(idat), expected + 1)
    except zlib.error as exc:
        raise ValueError('Invalid PNG pixels') from exc
    if (len(pixels) != expected or not decoder.eof or decoder.unused_data
            or decoder.unconsumed_tail or any(pixels[row * stride] > 4 for row in range(height))):
        raise ValueError('Invalid or oversized PNG pixels')


class ArtifactStore:
    """Application-owned bytes and references; callers authorize the owning session.

    A job service may use transaction() and put_in_transaction() to commit a job
    result and its artifact together. No device filename is used in a file path.
    """
    def __init__(self, path: str | Path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        try:
            self.db.execute('PRAGMA foreign_keys=ON')
            self.db.execute('''CREATE TABLE IF NOT EXISTS device_artifacts (
                artifact_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, job_id TEXT NOT NULL,
                media_type TEXT NOT NULL, byte_size INTEGER NOT NULL, display_name TEXT NOT NULL,
                sha256 TEXT NOT NULL, content BLOB NOT NULL)''')
            self.db.commit()
        except BaseException:
            self.db.close()
            raise

    @contextmanager
    def transaction(self):
        with self.lock, self.db:
            yield self.db

    def put_in_transaction(self, session_id, job_id, data, media_type, display_name=''):
        validate_png(data, media_type)
        if not isinstance(display_name, str) or len(display_name) > 256 or any(ord(c) < 32 for c in display_name):
            raise ValueError('Invalid artifact display name')
        reference = ArtifactReference(uuid.uuid4().hex, job_id, media_type, len(data))
        self.db.execute('INSERT INTO device_artifacts VALUES (?,?,?,?,?,?,?,?)',
                        (reference.artifact_id, session_id, job_id, media_type, len(data), display_name,
                         hashlib.sha256(data).hexdigest(), data))
        return reference

    def put(self, session_id, job_id, data, media_type, display_name=''):
        with self.transaction():
            return self.put_in_transaction(session_id, job_id, data, media_type, display_name)

    def read(self, session_id: str, reference: ArtifactReference) -> bytes:
        with self.lock:
            row = self.db.execute('SELECT job_id,media_type,byte_size,sha256,content FROM device_artifacts '
                                  'WHERE artifact_id=? AND session_id=?', (reference.artifact_id, session_id)).fetchone()
            if row is None:
                raise KeyError('Artifact not found in this session')
            job_id, media_type, size, digest, data = row
            if (job_id, media_type, size) != (reference.job_id, reference.media_type, reference.byte_size):
                raise ValueError('Artifact reference does not match stored identity')
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError('Artifact integrity check failed')
            return data

    def close(self):
        with self.lock:
            self.db.close()
