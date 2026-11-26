"""Multipart/form-data parsing for large drawing-set uploads.

Uploads are drawing sets of 100+ MB, so nothing is held in memory: the body
is spooled to a file in 1 MB chunks and the parts are located with mmap.
"""

from __future__ import annotations

import mmap
import re
import uuid
from pathlib import Path


class UploadError(Exception):
    """A user-facing problem with the submitted form."""


def safe_name(filename: str, fallback: str) -> str:
    name = Path(filename or "").name
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .")
    if not name.lower().endswith(".pdf"):
        name = (name or fallback) + ".pdf"
    return name


def parse_upload(content_type: str, rfile, length: int,
                 spool_dir: Path) -> tuple[dict, dict]:
    """Stream a multipart/form-data body to disk and split it into parts.

    Returns ({field: str}, {field: (filename, path_on_disk)}).
    """
    match = re.search(r'boundary=(?:"([^"]+)"|([^;\s]+))', content_type, re.I)
    if not content_type.lower().startswith("multipart/form-data") or not match:
        raise UploadError("expected a multipart/form-data upload")
    delim = b"--" + (match.group(1) or match.group(2)).encode("latin-1")
    spool_dir.mkdir(parents=True, exist_ok=True)
    spool = spool_dir / f"{uuid.uuid4().hex}.upload"
    fields: dict = {}
    files: dict = {}
    try:
        with spool.open("wb") as fh:
            remaining = length
            while remaining:
                chunk = rfile.read(min(1 << 20, remaining))
                if not chunk:
                    raise UploadError("the upload was interrupted")
                fh.write(chunk)
                remaining -= len(chunk)
        with spool.open("rb") as fh, \
                mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            pos = mm.find(delim)
            if pos < 0:
                raise UploadError("malformed upload")
            while True:
                pos += len(delim)
                if mm[pos:pos + 2] == b"--":  # closing delimiter
                    break
                if mm[pos:pos + 2] == b"\r\n":
                    pos += 2
                head_end = mm.find(b"\r\n\r\n", pos)
                if head_end < 0:
                    raise UploadError("malformed upload")
                headers = mm[pos:head_end].decode("utf-8", "replace")
                start = head_end + 4
                stop = mm.find(b"\r\n" + delim, start)
                if stop < 0:
                    raise UploadError("malformed upload (truncated)")
                name = re.search(r'\bname="([^"]*)"', headers)
                filename = re.search(r'\bfilename="([^"]*)"', headers)
                if name and filename:
                    if stop > start:
                        part = spool_dir / f"{uuid.uuid4().hex}.part"
                        with part.open("wb") as out:
                            for off in range(start, stop, 1 << 22):
                                out.write(mm[off:min(off + (1 << 22), stop)])
                        files[name.group(1)] = (filename.group(1), part)
                elif name:
                    fields[name.group(1)] = mm[start:stop].decode(
                        "utf-8", "replace").strip()
                pos = stop + 2
    except Exception:
        for _, part in files.values():
            part.unlink(missing_ok=True)
        raise
    finally:
        spool.unlink(missing_ok=True)
    return fields, files


def number(fields: dict, key: str, default: float, low: float,
           high: float) -> float:
    raw = fields.get(key, "")
    if raw == "":
        return default
    try:
        value = float(raw)
    except ValueError:
        raise UploadError(f"{key}: not a number ({raw!r})") from None
    if not low <= value <= high:
        raise UploadError(f"{key}: must be between {low:g} and {high:g}")
    return value
