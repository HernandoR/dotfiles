#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Prepare persistent Orca server state, start a loopback server, then reconcile agents."""

import argparse
import fcntl
import hashlib
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import tempfile
import time
from contextlib import closing
from pathlib import Path

import devpod
import env_links
import tomllib
from orca_agents import DATA, ORCA, rpc, run

REMOTE = Path.home() / ".orca-remote"
CONFIG = tomllib.loads((DATA / "orca.toml").read_text())["orca"]["server"]


def ready():
    try:
        return "settings" in rpc("settings.get", {})
    except (FileNotFoundError, ConnectionRefusedError):
        return False


def copy_state(src, dst):
    """SQLite online backup includes committed WAL pages. Skip process-local files."""

    def ignore(folder, names):
        skipped = {
            n
            for n in names
            if n.endswith(("-wal", "-shm", ".sock")) or (Path(folder) / n).is_socket()
        }
        if Path(folder) == src:
            skipped.update(
                {"daemon", "orca-runtime.json", "orcad.lock", "provider-processes"}
            )
        return skipped

    def copy(source, target):
        path = Path(source)
        if path.suffix == ".db":
            with (
                closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db,
                closing(sqlite3.connect(target)) as out,
            ):
                db.backup(out)
                if out.execute("pragma quick_check").fetchone() != ("ok",):
                    raise RuntimeError(f"Invalid database backup: {path.name}")
        else:
            shutil.copy2(source, target)

    shutil.copytree(src, dst, symlinks=True, ignore=ignore, copy_function=copy)
    dst.chmod(0o700)


SNAPSHOTS = (".orca.snapshot", ".orca.snapshot.previous", ".orca.snapshot.older")


def save_profile(root):
    if (
        ORCA.is_symlink()
        or not (ORCA / "orca-profile-index.json").is_file()
        or not any((ORCA / "profiles").glob("*/profile-state.db"))
    ):
        raise RuntimeError(
            "Missing or non-local Orca profile. Keeping existing snapshots."
        )
    if (
        not root.is_dir()
        or root.resolve() == ORCA.resolve()
        or ORCA.resolve() in root.resolve().parents
    ):
        raise RuntimeError("Check the Orca state volume")
    with (ORCA.parent / ".orca-backup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        publish_profile(root)


def publish_profile(root):
    # SQLite only opens local files. Publish closed, checked copies to the volume.
    snapshot, previous, older = (root / name for name in SNAPSHOTS)
    with (
        tempfile.TemporaryDirectory(dir=ORCA.parent) as local,
        tempfile.TemporaryDirectory(dir=root) as staging,
    ):
        backup = Path(local) / "profile"
        copy_state(ORCA, backup)
        stage = Path(staging) / "profile"
        shutil.copytree(backup, stage, symlinks=True)
        moves = []
        try:
            for src, dst in (
                (older, Path(staging) / "expired"),
                (previous, older),
                (snapshot, previous),
                (stage, snapshot),
            ):
                if src.exists():
                    src.rename(dst)
                    moves.append((src, dst))
        except OSError:
            for src, dst in reversed(moves):
                dst.rename(src)
            raise


def validate_restored(stage):
    if not (stage / "orca-profile-index.json").is_file() or not any(
        (stage / "profiles").glob("*/profile-state.db")
    ):
        raise ValueError("Missing Orca profile files")
    for path in stage.rglob("*.db"):
        if not path.is_symlink():
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                if db.execute("pragma quick_check").fetchone() != ("ok",):
                    raise ValueError(f"Invalid restored database: {path.name}")


def restore_profile(root):
    if ORCA.exists() and any(ORCA.iterdir()):
        return
    failed = []
    for name in SNAPSHOTS:
        snapshot = root / name
        if snapshot.is_dir():
            with tempfile.TemporaryDirectory(dir=ORCA.parent) as tmp:
                stage = Path(tmp) / "profile"
                shutil.copytree(snapshot, stage, symlinks=True)
                stage.chmod(0o700)
                try:
                    validate_restored(stage)
                except (sqlite3.DatabaseError, ValueError):
                    failed.append(name)
                    continue
                stage.replace(ORCA)
                print(f"Restored Orca from {name}")
                return
    if failed:
        raise SystemExit("No valid Orca snapshot. Check " + ", ".join(failed))
    ORCA.mkdir(mode=0o700, exist_ok=True)


def persist(root, live):
    if ORCA.is_symlink():
        raise SystemExit("Keep ~/.orca on local disk for SQLite WAL")
    if not root.parent.is_dir() or root.resolve() == Path.home().resolve():
        raise SystemExit("Check the Orca state volume before deploying")
    root.mkdir(mode=0o700, exist_ok=True)
    if not live:
        restore_profile(root)
    runner = env_links.Runner(False)
    entries = tomllib.loads((DATA / "envlinks.toml").read_text())["envlinks"]["orca"]
    for name, spec in entries.items():
        source = Path.home() / name
        target = root / name
        if source.is_symlink() and source.resolve() != target.resolve():
            raise SystemExit(f"Unexpected link at {source}")
        env_links.seed_target(runner, root, name, spec)
        env_links.preserve_dir(runner, root, name)
        env_links.place_link(runner, name, target, [])


def launcher():
    active = REMOTE / "orcad-active.json"
    if active.exists():
        version = json.loads(active.read_text())["active"]
        bundle = REMOTE / f"orcad-{version}"
        marker = bundle / ".runtime-node"
        digest = marker.read_text().strip() if marker.is_file() else ""
        node = REMOTE / "runtimes" / f"node-{digest}" / "bin/node"
        if digest and node.is_file() and (bundle / "orcad.js").is_file():
            return [node, bundle / "orcad.js"]
    system = platform.system().lower()
    arch = {"x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}[platform.machine()]
    version = CONFIG["version"]
    target = f"{system}-{arch}"
    dest = REMOTE / f"server-{version}-{target}"
    if system == "linux":
        asset = f"orca-server-linux-{arch}.tar.gz"
        cli = Path("bin/orca-ide")
    else:
        asset = f"Orca-{version}{'-arm64' if arch == 'arm64' else ''}-mac.zip"
        cli = Path("Orca.app/Contents/Resources/bin/orca")
    if not (dest / cli).is_file():
        with tempfile.TemporaryDirectory(dir=REMOTE) as tmp:
            archive = Path(tmp) / asset
            run(
                "curl",
                "-fsSL",
                "--retry",
                "2",
                "--max-time",
                "300",
                "-o",
                archive,
                f"{CONFIG['base_url']}/v{version}/{asset}",
            )
            with archive.open("rb") as f:
                if (
                    hashlib.file_digest(f, "sha256").hexdigest()
                    != CONFIG["sha256"][target]
                ):
                    raise SystemExit("Orca download checksum mismatch")
            stage = Path(tmp) / "unpacked"
            stage.mkdir()
            if system == "linux":
                run("tar", "-xzf", archive, "--strip-components=1", "-C", stage)
            else:
                run("ditto", "-x", "-k", archive, stage)
            if not (stage / cli).is_file():
                raise SystemExit("Missing Orca launcher in release")
            stage.rename(dest)
    return [dest / cli, "serve"]


def start():
    args = [
        *launcher(),
        "--bind",
        "127.0.0.1",
        "--port",
        str(CONFIG["port"]),
        "--no-pairing",
        "--refuse-public",
    ]
    with (ORCA / "dotfiles-server.log").open("ab") as log:
        proc = subprocess.Popen(
            args,
            env={**os.environ, "ORCA_USER_DATA_PATH": str(ORCA)},
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            cwd=Path.home(),
        )
    for _ in range(120):
        if ready():
            return
        if proc.poll() is not None:
            break
        time.sleep(0.5)
    raise SystemExit("Orca startup failed. Check ~/.orca/dotfiles-server.log")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-root", required=True, type=Path)
    parser.add_argument("--env", default="")
    args = parser.parse_args()
    os.umask(0o077)
    live = ready()
    persist(args.state_root, live)
    devpod.configure_bot(Path.home(), args.env, args.state_root)
    if not live:
        start()
    run("uv", "run", "--script", Path(__file__).with_name("orca_agents.py"))
    run(
        "uv",
        "run",
        "--script",
        Path(__file__).with_name("orca_backup.py"),
        "--state-root",
        args.state_root,
        "--install",
    )


if __name__ == "__main__":
    main()
