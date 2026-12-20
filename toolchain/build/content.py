"""Bounded-memory content hashing shared by staging, receipts and distribution."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
from threading import local

_reader = local()


def sha256(path: Path) -> str:
    # Allocating a 1 MiB bytes object for each small header or sidecar costs
    # more than reading it. A per-worker view also bounds memory for big maps.
    if not hasattr(_reader, "buffer"):
        _reader.buffer = memoryview(bytearray(256 * 1024))
    view = _reader.buffer
    digest = hashlib.sha256()
    with open(path, "rb", buffering=0) as stream:
        while size := stream.readinto(view):
            digest.update(view[:size])
    return digest.hexdigest()


def ordered_map(operation, items):
    """Keep file order stable and avoid one future per tiny asset."""
    count = len(items)
    if count < 24:
        return list(map(operation, items))
    workers = min(8, os.cpu_count() or 1)
    results = [None] * count

    def batch(start):
        for i in range(start, count, workers):
            results[i] = operation(items[i])

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(batch, range(workers)))
    return results
