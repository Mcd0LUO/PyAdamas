"""Deterministic tar.gz / zip writers shared by the release scripts.

Member order, timestamps, ownership and permission bits are normalized so the
same input tree yields byte-identical archives on any host. ``SOURCE_DATE_EPOCH``
overrides the timestamp; the default epoch is 0 (zip clamps it to 1980-01-01,
the earliest DOS timestamp).
"""
from __future__ import annotations

import gzip
import os
import stat
import tarfile
import time
import zipfile
from pathlib import Path

ZIP_EPOCH = 315532800  # 1980-01-01T00:00:00Z


def release_epoch(default: int = 0) -> int:
    raw = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    return int(raw) if raw else int(default)


def _is_executable(path: Path) -> bool:
    # Windows checkouts carry no POSIX execute bit; archive files there as 0644
    # so repeated builds on the same host stay byte-identical.
    if os.name == "nt":
        return False
    return bool(path.stat().st_mode & stat.S_IXUSR)


def _entries(items):
    """Expand (source, arcname) items into sorted (path, arcname, is_dir) rows."""
    rows = []
    for source, arcname in items:
        source = Path(source)
        if source.is_dir():
            rows.append((source, arcname, True))
            for child in sorted(source.rglob("*")):
                rel = child.relative_to(source).as_posix()
                rows.append((child, f"{arcname}/{rel}", child.is_dir()))
        else:
            rows.append((source, arcname, False))
    rows.sort(key=lambda row: row[1])
    return rows


def write_tar_gz(archive, items, epoch: int) -> Path:
    archive = Path(archive)

    def normalize(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.mtime = epoch
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        if info.isdir():
            info.mode = 0o755
        elif info.isfile():
            info.mode = 0o755 if info.mode & 0o111 else 0o644
        return info

    with archive.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=epoch) as stream:
            with tarfile.open(fileobj=stream, mode="w", format=tarfile.GNU_FORMAT) as tar:
                for path, arcname, _is_dir in _entries(items):
                    tar.add(path, arcname=arcname, recursive=False, filter=normalize)
    return archive


def write_zip(archive, items, epoch: int) -> Path:
    archive = Path(archive)
    stamp = time.gmtime(max(epoch, ZIP_EPOCH))
    date_time = (max(1980, stamp.tm_year), stamp.tm_mon, stamp.tm_mday,
                 stamp.tm_hour, stamp.tm_min, stamp.tm_sec)
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as stream:
        for path, arcname, is_dir in _entries(items):
            if is_dir:
                continue
            data = path.read_bytes()
            info = zipfile.ZipInfo(arcname, date_time=date_time)
            info.create_system = 3  # Unix, so external_attr is honoured
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100755 if _is_executable(path) else 0o100644) << 16
            stream.writestr(info, data)
    return archive
