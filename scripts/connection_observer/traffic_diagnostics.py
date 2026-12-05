#!/usr/bin/env python3
"""Start, stop, inspect and export per-user Xray captures on a service host."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import socket
import stat
import sys
import tempfile
import time
import uuid


DEFAULT_DIRECTORY = "/var/lib/marzban-node/traffic-diagnostics"
IDENTITY = re.compile(r"([1-9][0-9]{0,18})\.[A-Za-z0-9_.@-]{1,34}")
CAPTURE_ID = re.compile(r"[0-9a-f]{32}")
MIB = 1 << 20


def user_identity(value):
    if not IDENTITY.fullmatch(value):
        raise argparse.ArgumentTypeError("use the exact Xray identity, e.g. 7.alice")
    return value


def private_path(path, check):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    if not check(mode) or stat.S_IMODE(mode) & 0o077:
        raise ValueError(f"{path} must be a private, non-symlink path")
    return True


def save_control(path, control):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf-8") as temporary:
        try:
            json.dump(control, temporary)
            temporary.flush()
            os.fsync(temporary.fileno())
            os.replace(temporary.name, path)
        finally:
            Path(temporary.name).unlink(missing_ok=True)
    descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


@contextmanager
def control_lock(user_directory):
    path = user_directory / ".control.lock"
    private_path(path, stat.S_ISREG)
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def recorder_running(root):
    path = root / ".core.lock"
    if not private_path(path, stat.S_ISREG):
        return False
    with path.open("rb+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def read_control(path):
    if not private_path(path.parent, stat.S_ISDIR) or not private_path(path, stat.S_ISREG):
        return None
    control = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(control, dict) or not CAPTURE_ID.fullmatch(control.get("capture_id", "")):
        raise ValueError(f"Invalid capture ID in {path}")
    return control


def time_string(value):
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


def last_row(path):
    if not private_path(path, stat.S_ISREG):
        return None
    with path.open("rb") as capture:
        size = capture.seek(0, os.SEEK_END)
        capture.seek(max(0, size - 65536))
        lines = capture.read().split(b"\n")
    if len(lines) < 2 or not lines[-2]:
        return None
    try:
        value = json.loads(lines[-2])
        return value if isinstance(value, dict) else None
    except ValueError:
        return None


def status(root, path, identity):
    running = recorder_running(root)
    result = {"identity": identity, "recorder_running": running, "state": "idle"}
    control = read_control(path)
    if not control or control["identity"] != identity:
        return result
    log = path.with_name(control["capture_id"] + ".jsonl")
    result.update(control)
    result["file"] = str(log)
    last = last_row(log)
    if last and last["event"] == "capture_finished":
        result["state"] = last["outcome"]
    elif control.get("stopped_at"):
        result["state"] = "stopping" if running else "stopped"
    elif datetime.now(timezone.utc) >= datetime.fromisoformat(control["expires_at"]):
        result["state"] = "expired"
    elif not running:
        result["state"] = "recorder_unavailable"
    else:
        result["state"] = "recording" if last else "pending"
    return result


def await_status(root, path, identity, wait_while):
    deadline = time.monotonic() + 4
    while True:
        result = status(root, path, identity)
        if result["state"] not in wait_while or time.monotonic() >= deadline:
            return result
        time.sleep(0.1)


def start(args, path):
    root = args.directory
    root.mkdir(mode=0o700, exist_ok=True)
    private_path(root, stat.S_ISDIR)
    if not args.node or len(args.node.encode("utf-8")) > 100:
        raise ValueError("node label must be 1 to 100 bytes")
    deadline = time.monotonic() + 4
    while not recorder_running(root):
        if time.monotonic() >= deadline:
            raise ValueError("Xray recorder unavailable in this directory")
        time.sleep(0.1)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    private_path(path.parent, stat.S_ISDIR)
    with control_lock(path.parent):
        previous = read_control(path)
        now = datetime.now(timezone.utc)
        if previous and not previous.get("stopped_at") and now < datetime.fromisoformat(previous["expires_at"]):
            last = last_row(path.with_name(previous["capture_id"] + ".jsonl"))
            if not last or last["event"] != "capture_finished":
                raise ValueError(f"user ID already has an active capture for {previous['identity']}")
        save_control(path, {
            "capture_id": uuid.uuid4().hex,
            "identity": args.identity,
            "node": args.node,
            "starts_at": time_string(now),
            "expires_at": time_string(now + timedelta(minutes=args.minutes)),
            "max_bytes": args.max_mib * MIB,
        })
        return await_status(root, path, args.identity, {"pending"})


def stop(root, path, identity):
    if not private_path(root, stat.S_ISDIR) or not private_path(path.parent, stat.S_ISDIR):
        return status(root, path, identity)
    with control_lock(path.parent):
        control = read_control(path)
        now = datetime.now(timezone.utc)
        if (control and control["identity"] == identity and not control.get("stopped_at")
                and now < datetime.fromisoformat(control["expires_at"])):
            control["stopped_at"] = time_string(now)
            save_control(path, control)
        return await_status(root, path, identity, {"stopping"})


def export_files(roots, identity):
    user_id = IDENTITY.fullmatch(identity)[1]
    for root in dict.fromkeys(roots):
        user_dir = root / user_id
        if not private_path(root, stat.S_ISDIR) or not private_path(user_dir, stat.S_ISDIR):
            continue
        for log in sorted(user_dir.glob("*.jsonl")):
            if not CAPTURE_ID.fullmatch(log.stem) or not private_path(log, stat.S_ISREG):
                continue
            with log.open("rb") as stream:
                for line in stream:
                    if not line.endswith(b"\n"):
                        raise ValueError(f"Incomplete record in {log}")
                    row = json.loads(line)
                    if not isinstance(row, dict):
                        raise ValueError(f"Invalid record in {log}")
                    if row.get("identity") == identity:
                        yield line


def export(args):
    roots = args.from_directory or [args.directory]
    rows = export_files(roots, args.identity)
    if args.output:
        with tempfile.NamedTemporaryFile(dir=args.output.parent) as output:
            output.writelines(rows)
            output.flush()
            os.link(output.name, args.output)
    else:
        sys.stdout.buffer.writelines(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path,
                        default=Path(os.environ.get("MARZBAN_TRAFFIC_DIAGNOSTICS_DIR") or DEFAULT_DIRECTORY))
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("start", "status", "stop", "export"):
        sub = commands.add_parser(command)
        sub.add_argument("identity", type=user_identity)
        if command == "start":
            sub.add_argument("--node", default=socket.gethostname(), help="service-host label included in the archive")
            sub.add_argument("--minutes", type=int, default=30, metavar="1-60")
            sub.add_argument("--max-mib", type=int, default=128, metavar="1-512")
        elif command == "export":
            sub.add_argument("--from-directory", type=Path, action="append",
                             help="include a copied node archive directory; repeat for multiple nodes")
            sub.add_argument("--output", type=Path, help="create a private JSONL file; defaults to stdout")
    args = parser.parse_args()
    if args.command == "start" and (not 1 <= args.minutes <= 60 or not 1 <= args.max_mib <= 512):
        parser.error("--minutes must be 1–60 and --max-mib must be 1–512")
    if not args.directory.is_absolute():
        parser.error("--directory must be the absolute capture directory on this host")
    try:
        if args.command == "export":
            export(args)
            return
        user_id = IDENTITY.fullmatch(args.identity)[1]
        path = args.directory / user_id / "capture.json"
        if private_path(args.directory, stat.S_ISDIR):
            private_path(path.parent, stat.S_ISDIR)
        if args.command == "start":
            result = start(args, path)
        elif args.command == "stop":
            result = stop(args.directory, path, args.identity)
        else:
            result = status(args.directory, path, args.identity)
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
