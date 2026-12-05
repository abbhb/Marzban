"""Read snapshots of private Xray diagnostic archives from configured volumes."""

from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import re
import stat


USER_DIRECTORY = re.compile(r"[1-9][0-9]{0,18}")
CAPTURE_ID = re.compile(r"[0-9a-f]{32}")
IDENTITY = re.compile(r"([1-9][0-9]{0,18})\.[A-Za-z0-9_.@-]{1,34}")
MAX_ROW_BYTES = 65536
MAX_ARCHIVE_BYTES = 512 << 20


@contextmanager
def private_directory(name, parent=None):
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        if os.fstat(fd).st_mode & 0o077:
            raise PermissionError("Archive directory is not private")
        yield fd
    finally:
        os.close(fd)


def open_archive(user_dir, capture_id):
    fd = os.open(
        f"{capture_id}.jsonl", os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=user_dir,
    )
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_size > MAX_ARCHIVE_BYTES:
            raise PermissionError("Invalid archive file")
        return os.fdopen(fd, "rb"), info.st_size
    except BaseException:
        os.close(fd)
        raise


def read_header(stream, size, user_id, capture_id):
    header = stream.readline(min(size, MAX_ROW_BYTES))
    if not header.endswith(b"\n"):
        return None
    try:
        row = json.loads(header)
        if not isinstance(row, dict) or row.get("version") != 1 or row.get("event") not in (
            "capture_started", "capture_resumed",
        ):
            return None
        identity, node, timestamp = row["identity"], row["node"], row["timestamp"]
        match = IDENTITY.fullmatch(identity)
        if not match or match[1] != user_id or row.get("capture_id") != capture_id or not 0 < len(node) <= 100:
            return None
        if not isinstance(node, str) or datetime.fromisoformat(timestamp).utcoffset() is None:
            return None
        return {"identity": identity, "node": node, "started_at": timestamp}
    except (ValueError, TypeError, KeyError):
        return None


def list_archives(directories, search, offset, limit):
    archives = []
    unavailable = 0
    for source, root in enumerate(directories):
        if not Path(root).is_absolute():
            unavailable += 1
            continue
        try:
            with private_directory(root) as root_fd:
                archives.extend(archives_in(root_fd, source, search.casefold()))
        except FileNotFoundError:
            continue
        except OSError:
            unavailable += 1
    archives.sort(key=lambda row: (row["started_at"], row["capture_id"]), reverse=True)
    return {"archives": archives[offset:offset + limit], "total": len(archives), "unavailable": unavailable}


def archives_in(root, source, search):
    for user_id in os.listdir(root):
        if not USER_DIRECTORY.fullmatch(user_id):
            continue
        try:
            with private_directory(user_id, root) as user_dir:
                for name in os.listdir(user_dir):
                    capture_id = name.removesuffix(".jsonl")
                    if name == capture_id or not CAPTURE_ID.fullmatch(capture_id):
                        continue
                    try:
                        stream, size = open_archive(user_dir, capture_id)
                        with stream:
                            row = read_header(stream, size, user_id, capture_id)
                    except OSError:
                        continue
                    if row and search in f"{row['identity']} {row['node']}".casefold():
                        yield {**row, "source": source, "user_id": user_id, "capture_id": capture_id, "bytes": size}
        except OSError:
            continue


def archive_snapshot(directories, source, user_id, capture_id):
    if not 0 <= source < len(directories) or not Path(directories[source]).is_absolute():
        raise FileNotFoundError
    if not USER_DIRECTORY.fullmatch(user_id) or not CAPTURE_ID.fullmatch(capture_id):
        raise FileNotFoundError
    with private_directory(directories[source]) as root:
        with private_directory(user_id, root) as user_dir:
            stream, size = open_archive(user_dir, capture_id)
    try:
        if read_header(stream, size, user_id, capture_id) is None:
            raise FileNotFoundError
        stream.seek(0)
        return stream, size
    except BaseException:
        stream.close()
        raise


def stream_snapshot(stream, size):
    with stream:
        remaining = size
        while remaining:
            chunk = stream.read(min(remaining, 1 << 16))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk
