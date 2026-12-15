"""Host-local raster cache. Never cache an authorization decision or a document."""

import fcntl
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

_LIMIT = 128 * 1024 * 1024


def raster(key, render):
    root = (
        Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        / "duxue-diagrams-v1"
    )
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = root / (key + ".png")
    try:
        return path.read_bytes()
    except FileNotFoundError:
        pass
    # Four process-shared slots bound Chromium concurrency and coalesce identical misses.
    with (root / f"slot-{int(key[:2], 16) % 4}").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            return path.read_bytes()
        except FileNotFoundError:
            pass
        raw = render()
        if not raw or len(raw) > 10 * 1024 * 1024:
            raise ValueError("diagram unavailable")
        with NamedTemporaryFile(dir=root, delete=False) as temp:
            temp.write(raw)
        os.replace(temp.name, path)
        entries = []
        for file in root.glob("*.png"):
            try:
                stat = file.stat()
            except FileNotFoundError:
                continue
            entries.append((stat.st_mtime_ns, file, stat.st_size))
        size = 0
        for _, file, length in sorted(entries, reverse=True):
            size += length
            if size > _LIMIT:
                file.unlink(missing_ok=True)
        return raw
