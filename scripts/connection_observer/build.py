#!/usr/bin/env python3
"""Add connection observations and optional per-user capture to a pinned Xray checkout.

Builds an artifact only. Never installs it or restarts a local/remote service.
"""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

ORIGINAL = "func DialSystem(ctx context.Context, dest net.Destination, sockopt *SocketConfig) (net.Conn, error) {"
REPLACEMENT = ORIGINAL.replace("DialSystem(", "marzbanOriginalDialSystem(")
TRAFFIC_IMPORT = '\t"github.com/xtls/xray-core/common/marzbantraffic"'
TRAFFIC_PATCH = Path(__file__).with_name("traffic.patch")
TRAFFIC_GO = Path(__file__).with_name("traffic")


def insert(text, original, replacement, path):
    if text.count(replacement) == 1:
        return text
    if text.count(original) != 1:
        raise ValueError(f"Unrecognized Xray code in {path}; review this version before patching")
    return text.replace(original, replacement, 1)


def traffic_patch(source, directory, observer):
    package = source / "common/marzbantraffic"
    if directory is not None or (package / "directory.go").exists():
        cmd = ["git", "apply", "--whitespace=error"]
        reverse = ["--reverse"]
        already_applied = subprocess.run(
            [*cmd, "--check", *(reverse if directory else []), str(TRAFFIC_PATCH.resolve())],
            cwd=source, capture_output=True,
        ).returncode == 0
        if not already_applied:
            subprocess.run(
                [*cmd, *([] if directory else reverse), str(TRAFFIC_PATCH.resolve())], cwd=source, check=True,
            )
    if directory is None:
        return observer

    observer = insert(observer, '\t"github.com/xtls/xray-core/common/log"',
                      '\t"github.com/xtls/xray-core/common/log"\n' + TRAFFIC_IMPORT, "observer.go")
    observer = insert(observer, "\tconn, err := marzbanOriginalDialSystem(ctx, dest, sockopt)",
                      "\tdiagnostic := marzbantraffic.BeginDial(ctx, dest)\n"
                      "\tconn, err := marzbanOriginalDialSystem(ctx, dest, sockopt)\n"
                      "\tdiagnostic.Finish(conn, err)", "observer.go")

    package.mkdir(exist_ok=True)
    for file in sorted(TRAFFIC_GO.glob("*.go")):
        shutil.copyfile(file, package / file.name)
    path_literal = json.dumps(directory, ensure_ascii=False)
    (package / "directory.go").write_text(f"package marzbantraffic\n\nconst defaultDirectory = {path_literal}\n")
    return observer


def patch(source, traffic_directory=None):
    dialer = source / "transport/internet/dialer.go"
    observer = source / "transport/internet/marzban_observer.go"
    value = dialer.read_text()
    if REPLACEMENT in value and ORIGINAL not in value:
        pass
    elif value.count(ORIGINAL) == 1 and REPLACEMENT not in value:
        value = value.replace(ORIGINAL, REPLACEMENT)
    else:
        raise ValueError("Unrecognized Xray DialSystem signature; review this version before patching")
    observer_text = traffic_patch(source, traffic_directory, Path(__file__).with_name("observer.go").read_text())
    dialer.write_text(value)
    observer.write_text(observer_text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--traffic-diagnostics-dir", type=Path,
                        help="enable per-user capture in this absolute directory on the running node")
    args = parser.parse_args()
    source = args.source.resolve()
    if not (source / "go.mod").is_file():
        parser.error("--source must be an Xray source checkout at a reviewed tag/commit")
    if args.traffic_diagnostics_dir is not None and not args.traffic_diagnostics_dir.is_absolute():
        parser.error("--traffic-diagnostics-dir must be an absolute path on the running node")
    traffic_directory = str(args.traffic_diagnostics_dir) if args.traffic_diagnostics_dir else None
    go_env = json.loads(subprocess.check_output(["go", "env", "-json", "GOOS", "GOARCH", "GOVERSION"], cwd=source, text=True))
    if traffic_directory and go_env["GOOS"] not in ("linux", "darwin"):
        parser.error("traffic diagnostics require a Linux or macOS Xray build")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
    print("Building observer from Xray commit " + revision, flush=True)
    patch(source, traffic_directory)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["go", "build", "-trimpath", "-o", str(args.output.resolve()), "./main"], cwd=source, check=True)
    manifest = {
        "xray_commit": revision,
        "observer_sha256": hashlib.sha256(Path(__file__).with_name("observer.go").read_bytes()).hexdigest(),
        "binary_sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
        **go_env,
    }
    if traffic_directory:
        manifest["traffic_diagnostics_dir"] = traffic_directory
        manifest["traffic_patch_sha256"] = hashlib.sha256(TRAFFIC_PATCH.read_bytes()).hexdigest()
    args.output.with_name(args.output.name + ".json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
