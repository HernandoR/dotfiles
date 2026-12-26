#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Local WAL-safe snapshots for the mewtant pod. Never import legacy env links."""

import argparse
import fcntl
import filecmp
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib
from contextlib import closing
from pathlib import Path

HOME = Path.home()
STATE = HOME / ".local/state/dotfiles/pod-backup"
PROFILES = {"codex": HOME / ".codex", "rex": HOME / ".local/state/rex"}
LIMIT = 512 * 1024**2
INTERVAL = 300
BACKUP_ERRORS = (
    OSError,
    ValueError,
    RuntimeError,
    EOFError,
    sqlite3.Error,
    zipfile.BadZipFile,
    zlib.error,
)
TREES = {
    "rex": {"servers", "terminal"},
    "codex": {
        "skills",
        "sessions",
        "archived_sessions",
        "memories",
        "rules",
        "prompts",
        "agents",
        "automations",
    },
}


def allowed(name, path):
    if any(
        p.lower()
        in {
            "tmp",
            "cache",
            ".cache",
            "__pycache__",
            ".git",
            "node_modules",
            ".env",
            "auth",
            "credentials",
            "tokens",
        }
        or p.lower().endswith(
            (
                ".lock",
                ".sock",
                ".tmp",
                ".pid",
                "-wal",
                "-shm",
                "-journal",
                ".log",
                ".bak",
                ".pyc",
            )
        )
        or re.match(
            r"(?i)^\.?(auth|credentials?|tokens?|secrets?|cookies?|env)[._-]", p
        )
        for p in path.parts
    ):
        return False
    if name == "rex":
        return bool(
            re.fullmatch(
                r"host-id|machine-owner|servers/[a-f0-9]+/snapshot/(snapshot\.db|blocks/.+)"
                r"|terminal/[^/]+/[^/]+\.snap",
                path.as_posix(),
            )
        )
    return (
        path.parts[0] in TREES["codex"]
        or path.as_posix()
        in {
            "config.toml",
            "hooks.json",
            "installation_id",
            "history.jsonl",
            "session_index.jsonl",
        }
        or bool(
            re.fullmatch(
                r"(state|goals|memories|queue|thread_history|turn_metadata|logs)_\d+\.sqlite",
                path.as_posix(),
            )
        )
    )


def check_db(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity")


def snapshot(src, dst):
    with closing(sqlite3.connect(src.as_uri() + "?mode=ro", uri=True)) as db:
        if (
            db.execute("PRAGMA page_count").fetchone()[0]
            * db.execute("PRAGMA page_size").fetchone()[0]
            > LIMIT
        ):
            raise ValueError("database too large")
        with closing(sqlite3.connect(dst)) as out:
            db.backup(out, pages=256)
            out.execute("PRAGMA journal_mode=DELETE")
            check_db(out)


def verify(name, archive, stage=None):
    with zipfile.ZipFile(archive) as z:
        files = z.infolist()
        if len(files) > 50000 or sum(i.file_size for i in files) > LIMIT:
            raise ValueError("size")
        names = {i.filename for i in files if i.file_size}
        if name == "rex" and not {"machine-owner", "host-id"} <= names:
            raise ValueError("identity")
        if (
            name == "codex"
            and "config.toml" not in names
            and not any(re.fullmatch(r"state_\d+\.sqlite", n) for n in names)
        ):
            raise ValueError("empty profile")
        for i in files:
            p = Path(i.filename)
            if p.is_absolute() or ".." in p.parts or not allowed(name, p):
                raise ValueError("unsafe member")
            with z.open(i) as stream:
                if stage is None:
                    while stream.read(1024**2):
                        pass
                    continue
                dst = stage / p
                dst.parent.mkdir(parents=True, exist_ok=True)
                with dst.open("xb") as out:
                    shutil.copyfileobj(stream, out)
                dst.chmod(0o700 if i.external_attr >> 16 & 0o100 else 0o600)
                if dst.suffix in {".sqlite", ".db"}:
                    with closing(
                        sqlite3.connect(dst.as_uri() + "?immutable=1", uri=True)
                    ) as db:
                        check_db(db)


def generations(folder):
    return sorted(folder.glob("[0-9]*.zip"), reverse=True)


def save(name, src, folder):
    if src.resolve() != src or not src.is_dir():
        raise ValueError("missing local profile")
    with tempfile.TemporaryDirectory(dir=STATE, prefix="job-") as tmp:
        archive = Path(tmp) / "snapshot.zip"
        total = 0
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as z:

            def fail(error):
                raise error

            for base, dirs, files in os.walk(src, onerror=fail):
                if Path(base) == src:
                    dirs[:] = [d for d in dirs if d in TREES[name]]
                for file in files:
                    path = Path(base) / file
                    rel = path.relative_to(src)
                    if not allowed(name, rel):
                        continue
                    st = path.lstat()
                    if not stat.S_ISREG(st.st_mode):
                        continue
                    if path.suffix in {".sqlite", ".db"}:
                        if not st.st_size or path.resolve() != path:
                            raise ValueError("unsafe database")
                        path_copy = Path(tmp) / "db"
                        snapshot(path, path_copy)
                        total += path_copy.stat().st_size
                        if total > LIMIT:
                            raise ValueError("size")
                        z.write(path_copy, str(rel))
                        path_copy.unlink()
                    else:
                        total += st.st_size
                        if total > LIMIT:
                            raise ValueError("size")
                        with os.fdopen(
                            os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb"
                        ) as f:
                            info = zipfile.ZipInfo(str(rel))
                            info.external_attr = (st.st_mode & 0o700) << 16
                            info.compress_type = zipfile.ZIP_DEFLATED
                            with z.open(info, "w") as out:
                                remaining = st.st_size
                                while remaining:
                                    chunk = f.read(min(remaining, 1024**2))
                                    if not chunk:
                                        raise ValueError("file truncated")
                                    out.write(chunk)
                                    remaining -= len(chunk)
                    if total > LIMIT or len(z.filelist) > 50000:
                        raise ValueError("size")
        if archive.stat().st_size > LIMIT + 16 * 1024**2:
            raise ValueError("archive too large")
        verify(name, archive)
        if shutil.disk_usage(folder).free < 10 * 1024**3:
            raise OSError("space reserve")
        pending = folder / ".pending"
        pending.unlink(missing_ok=True)
        try:
            with archive.open("rb") as f, pending.open("xb") as out:
                shutil.copyfileobj(f, out)
                out.flush()
                os.fsync(out.fileno())
            if not filecmp.cmp(archive, pending, shallow=False):
                raise ValueError("FSx verification")
            stamp = time.time_ns()
            pending.rename(folder / f"{stamp}.zip")
        finally:
            pending.unlink(missing_ok=True)
        for old in generations(folder)[3:]:
            old.unlink()
        (STATE / f"{name}.last-success").write_text(f"{stamp // 10**9}\n")


def restore(name, dest, folder):
    if (
        dest.resolve() != dest
        or dest.is_symlink()
        or (dest.exists() and (not dest.is_dir() or any(dest.iterdir())))
    ):
        return "occupied"
    copies = generations(folder)
    if not copies:
        return "no snapshot"
    dest.parent.mkdir(parents=True, exist_ok=True)
    for archive in copies:
        if archive.is_symlink() or archive.stat().st_size > LIMIT + 16 * 1024**2:
            continue
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            stage = Path(tmp) / "profile"
            stage.mkdir()
            try:
                verify(name, archive, stage)
            except BACKUP_ERRORS as exc:
                print(
                    name,
                    "skipping invalid snapshot",
                    type(exc).__name__,
                    file=sys.stderr,
                )
                continue
            stage.rename(dest)  # Linux refuses to replace a nonempty directory.
            return archive.name
    raise ValueError("no valid generation")


def audit(name, folder):
    """Exercise the restore path on local scratch storage without touching HOME profiles."""
    copies = generations(folder)
    if not copies:
        raise ValueError("no snapshots")
    for archive in copies:
        if archive.is_symlink() or archive.stat().st_size > LIMIT + 16 * 1024**2:
            raise ValueError("unsafe snapshot")
        with tempfile.TemporaryDirectory(dir=STATE, prefix="job-") as tmp:
            verify(name, archive, Path(tmp))
        print(name, archive.name, "OK")


def run(root, restoring, auditing=False):
    if not root.is_dir() or root.resolve() != root:
        raise ValueError("state root")
    with (STATE / "job.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        # A timed-out subprocess may have left local scratch data.
        for stale in STATE.glob("job-*"):
            if stale.is_dir() and not stale.is_symlink():
                shutil.rmtree(stale)
        failed = False
        for name, path in PROFILES.items():
            try:
                folder = root / f".{name}.pod-snapshots"
                if not auditing:
                    folder.mkdir(mode=0o700, exist_ok=True)
                st = folder.lstat()
                if (
                    not stat.S_ISDIR(st.st_mode)
                    or st.st_uid != os.getuid()
                    or st.st_mode & 0o077
                ):
                    raise ValueError("unsafe folder")
                if auditing:
                    audit(name, folder)
                elif restoring:
                    print(name, restore(name, path, folder))
                else:
                    if (
                        path.is_symlink()
                        or not path.exists()
                        or (
                            name == "rex"
                            and not all(
                                (path / key).is_file()
                                for key in ("host-id", "machine-owner")
                            )
                        )
                        or (
                            name == "codex"
                            and not (path / "config.toml").is_file()
                            and not any(path.glob("state_*.sqlite"))
                        )
                    ):
                        print(
                            name,
                            "not initialized, keeping snapshots",
                            file=sys.stderr,
                            flush=True,
                        )
                        continue
                    save(name, path, folder)
            except BACKUP_ERRORS as exc:
                failed = True
                print(
                    time.ctime(), name, type(exc).__name__, file=sys.stderr, flush=True
                )
        return int(failed)


def initial(root):
    # A backup failure must not prevent the independent Orca startup hook.
    try:
        subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--state-root", str(root)],
            check=True,
            timeout=INTERVAL - 10,
        )
    except (OSError, subprocess.SubprocessError):
        print("Initial pod backup failed. Check last-success markers.", file=sys.stderr)
    return 0


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--state-root", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--restore", action="store_true")
    mode.add_argument(
        "--verify", action="store_true", help="test all generations locally"
    )
    mode.add_argument("--install", action="store_true")
    mode.add_argument("--loop-fd", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    STATE.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--state-root",
        str(args.state_root),
    ]
    if args.install:
        with (STATE / "timer.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return initial(args.state_root)
            with (STATE / "errors.log").open("ab") as log:
                proc = subprocess.Popen(
                    cmd + ["--loop-fd", str(lock.fileno())],
                    pass_fds=(lock.fileno(),),
                    start_new_session=True,
                    cwd=HOME,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=log,
                )
            (STATE / "timer.pid").write_text(f"{proc.pid}\n")
        return initial(args.state_root)
    if args.loop_fd is not None:
        os.set_inheritable(args.loop_fd, False)
        deadline = time.monotonic()
        while True:
            deadline += INTERVAL
            time.sleep(max(1, deadline - time.monotonic()))
            try:
                subprocess.run(cmd, check=True, timeout=INTERVAL - 10)
            except (OSError, subprocess.SubprocessError) as exc:
                print(time.ctime(), type(exc).__name__, file=sys.stderr, flush=True)
    return run(args.state_root, args.restore, args.verify)


if __name__ == "__main__":
    sys.exit(main())
