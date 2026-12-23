"""Fast reads of large session files, and private writes."""

from __future__ import annotations

import os
import re
from pathlib import Path

HEAD_BYTES = 256 * 1024
TAIL_BYTES = 768 * 1024
BLOCK_BYTES = 16 * 1024 * 1024

_TIMESTAMP = re.compile(rb'"timestamp":"([^"]+)"')


def read_ends(path: str, tail_bytes: int = TAIL_BYTES) -> list[list[str]]:
    """The lines of a file: one list for a small file, the head and the tail for a large one.

    Session files can be larger than 1 GB. The head holds the folder and the first prompt, the tail holds the status.
    """
    size = os.path.getsize(path)
    with open(path, "rb") as file:
        chunks = [file.read(HEAD_BYTES)]
        if size > HEAD_BYTES + tail_bytes:
            file.seek(size - tail_bytes)
            chunks.append(file.read())
        else:
            chunks[0] += file.read()
    parts = [chunk.decode("utf-8", "replace").split("\n") for chunk in chunks]
    if len(parts) == 2:
        del parts[1][0]  # the seek landed in the middle of this line
    return parts


def count_marker(path: str, marker: bytes, timestamp_first: bool) -> tuple[int, str]:
    """Count a marker in the whole file. Also return the timestamp of the last line that holds it.

    `timestamp_first` says if the timestamp is before or after the marker in its line.
    """
    count, stamp, carry = 0, "", b""
    with open(path, "rb") as file:
        while block := file.read(BLOCK_BYTES):
            data = carry + block
            count += data.count(marker)
            at = data.rfind(marker)
            if at >= 0:
                area = data[max(0, at - 200) : at] if timestamp_first else data[at : at + 1200]
                stamps = _TIMESTAMP.findall(area)
                if stamps:
                    stamp = stamps[-1 if timestamp_first else 0].decode("ascii", "replace")
            # The carry is one byte shorter than the marker, so a marker is never counted twice.
            carry = data[-len(marker) + 1 :]
    return count, stamp


def write_private(path: Path, text: str) -> None:
    """Replace a file in one step. Only this user can read it, because it holds text from conversations."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    descriptor = os.open(temporary, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8", errors="replace") as file:
        file.write(text)
    os.replace(temporary, path)
