#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Install or run the per-user Orca snapshot timer."""

import argparse
import fcntl
import os
import platform
import plistlib
import subprocess
import sys
import time
from pathlib import Path

from orca_server import save_profile

LABEL = "local.dotfiles.orca-backup"
INTERVAL = 300
STATE = Path.home() / ".local/state/dotfiles/orca-backup"


def command(root):
    return [
        str(Path(sys.executable).resolve()),
        str(Path(__file__).resolve()),
        "--state-root",
        str(root),
    ]


def launch_agent(root):
    domain = f"gui/{os.getuid()}"
    agent = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
    agent.parent.mkdir(parents=True, exist_ok=True)
    data = plistlib.dumps(
        {
            "Label": LABEL,
            "ProgramArguments": command(root),
            "RunAtLoad": True,
            "StartInterval": INTERVAL,
            "StandardErrorPath": str(STATE / "errors.log"),
        }
    )
    loaded = (
        subprocess.run(
            ["launchctl", "print", f"{domain}/{LABEL}"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode
        == 0
    )
    if agent.exists() and agent.read_bytes() == data and loaded:
        backup(root)
        return False
    if loaded:
        subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], check=True)
    agent.write_bytes(data)
    subprocess.run(["launchctl", "bootstrap", domain, str(agent)], check=True)
    return True


def install(root):
    if platform.system() == "Darwin":
        return launch_agent(root)
    # The devpod has sshd as PID 1. Pass the held lock to the detached timer.
    with (STATE / "timer.lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            backup(root)
            return False
        with (STATE / "errors.log").open("ab") as log:
            proc = subprocess.Popen(
                [*command(root), "--loop-fd", str(lock.fileno())],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                pass_fds=(lock.fileno(),),
                start_new_session=True,
                cwd=Path.home(),
            )
        (STATE / "timer.pid").write_text(str(proc.pid) + "\n")
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-root", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--install", action="store_true")
    mode.add_argument("--loop-fd", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    os.umask(0o077)
    STATE.mkdir(parents=True, exist_ok=True)
    root = args.state_root.absolute()
    if args.install:
        marker = STATE / "last-success"
        before = marker.stat().st_mtime_ns if marker.exists() else None
        if install(root):
            for _ in range(120):
                if marker.exists() and marker.stat().st_mtime_ns != before:
                    break
                time.sleep(0.5)
            else:
                raise SystemExit(
                    f"First Orca backup unconfirmed. Check {STATE / 'errors.log'}"
                )
    elif args.loop_fd is not None:
        os.set_inheritable(args.loop_fd, False)
        while True:
            start = time.monotonic()
            try:
                subprocess.run(command(root), check=True, timeout=INTERVAL - 10)
            except (OSError, subprocess.SubprocessError) as exc:
                print(time.ctime(), exc, file=sys.stderr, flush=True)
            time.sleep(max(1, INTERVAL - (time.monotonic() - start)))
    else:
        backup(root)


def backup(root):
    save_profile(root)
    (STATE / "last-success").write_text(str(int(time.time())) + "\n")


if __name__ == "__main__":
    main()
