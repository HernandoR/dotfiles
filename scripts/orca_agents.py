#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Provision missing CLIs and apply the reviewed Agent choices on a running Orca server."""

import argparse
import json
import os
import shutil
import socket
import subprocess
import uuid
from pathlib import Path

import tomllib

DATA = Path(__file__).resolve().parents[1] / "home/.chezmoidata"
ORCA = Path.home() / ".orca"


def rpc(method, params):
    # Only the local Unix socket. Never copy the runtime token to another machine.
    runtime = json.loads((ORCA / "orca-runtime.json").read_text())
    endpoint = next(t["endpoint"] for t in runtime["transports"] if t["kind"] == "unix")
    request = {
        "id": str(uuid.uuid4()),
        "authToken": runtime["authToken"],
        "method": method,
        "params": params,
    }
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(30)
        client.connect(endpoint)
        client.sendall(json.dumps(request).encode() + b"\n")
        with client.makefile("rb") as stream:
            reply = json.loads(stream.readline())
    if not reply["ok"]:
        raise RuntimeError(reply["error"]["message"])
    return reply["result"]


def run(*args):
    subprocess.run(args, check=True, stdin=subprocess.DEVNULL)


def detected():
    installed = json.loads(
        subprocess.check_output(
            [
                ORCA / "cli/bin/orca",
                "agent",
                "installed",
                "--environment",
                "local",
                "--json",
            ],
            stdin=subprocess.DEVNULL,
        )
    )["result"]["agents"]
    return {a["id"]: a["default"] for a in installed}


def provision():
    found = detected()
    expected = set()
    for filename, manager in [("mise", "mise"), ("node", "npm")]:
        tools = tomllib.loads((DATA / f"{filename}.toml").read_text())["orca"][manager]
        for binary, package in tools.items():
            agent = "antigravity" if binary == "agy" else binary
            expected.add(agent)
            if agent in found or shutil.which(binary):
                continue
            if manager == "mise":
                run("mise", "use", "-g", f"{binary}@{package}", "--yes")
            else:
                run(
                    "npm",
                    "install",
                    "-g",
                    "--prefix",
                    str(Path.home() / ".local"),
                    "--ignore-scripts",
                    package,
                )
    # Claude Code is installed by scripts/agents.py, not mise/npm.
    if (
        "claude" in found
        or shutil.which("claude")
        or os.access(Path.home() / ".local/bin/claude", os.X_OK)
    ):
        expected.add("claude")
    return expected


def setting_matches(key, current_value, desired_value):
    if key == "disabledTuiAgents":
        return isinstance(current_value, list) and set(current_value) == set(
            desired_value
        )
    return current_value == desired_value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-only", action="store_true")
    args = parser.parse_args()
    current = rpc("settings.get", {})["settings"]
    expected = provision()
    if args.install_only:
        return
    prefs = tomllib.loads((DATA / "orca.toml").read_text())["orca"]["preferences"]
    if set(prefs) != {"disabledTuiAgents", "agentDefaultSurface"}:
        raise SystemExit("Unexpected Orca settings keys")
    if expected.intersection(prefs["disabledTuiAgents"]):
        raise SystemExit("Orca preferences conflict with the CLI inventory")
    patch = {
        k: v for k, v in prefs.items() if not setting_matches(k, current.get(k), v)
    }
    if patch:
        rpc("settings.update", patch)
    actual = rpc("settings.get", {})["settings"]
    if any(not setting_matches(k, actual.get(k), v) for k, v in prefs.items()):
        raise SystemExit("Orca did not apply all Agent settings")
    agents = detected()
    if agents.keys() != expected:
        raise SystemExit(f"Check Orca CLI detection and PATH: {agents}")
    print("Orca agents:", ", ".join(sorted(agents)))


if __name__ == "__main__":
    main()
