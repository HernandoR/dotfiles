#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Local DevPod instruction view and per-Bot Claude description limit."""

import hashlib
import json
import os
import platform
import re
import stat
import sys
import tempfile
from pathlib import Path

# Condense only the reviewed owner text. New owner rules must remain visible.
REVIEWED = "e3d2496d68bc46eb4b764c310d530d4e483e8cfdcc0cebdfa9361c0760b9ba38"
VIEW = Path(".local/state/dotfiles/devpod-agents")


def active(home, env, root):
    return (
        env == "mewtant"
        and platform.system() == "Linux"
        and "-dev-pod" in platform.node()
        and root.is_relative_to("/fsx")
        and (home / ".jc_env.sh").is_file()
    )


def replace(path, content, previous):
    """Never follow an unexpected link or clobber a concurrent edit."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Unexpected local path: {path}")
    if previous == content:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        stream.write(content)
    try:
        if previous is None:
            os.link(tmp, path)
        else:
            if path.is_symlink() or path.read_bytes() != previous:
                raise ValueError(f"Changed while provisioning: {path}")
            tmp.chmod(stat.S_IMODE(path.stat().st_mode))
            tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def instructions(source):
    # Strip the retired routing example, including its internal service alias.
    cleaned = re.sub(
        r"Any `\*\.ts\.net` URL .*?dagster-hp.*",
        "Never fetch *.ts.net by any client. Find the supported in-cluster service instead.",
        source,
    )
    reference = (
        "\n".join(
            line
            for line in cleaned.splitlines()
            if not re.search(
                r"dagster-hp|hp-dagster|dagster-dagster-webserver", line, re.IGNORECASE
            )
        )
        + "\n"
    )
    if hashlib.sha256(source.encode()).hexdigest() != REVIEWED:
        return reference, reference
    # Resolve private identity values on the host. Never put them in the repo.
    profile = re.search(r"`AWS_PROFILE=([\w-]+)`", source)[1]
    arn = re.search(r"`(arn:aws:iam::\d+:role/[\w-]+)`", source)[1]
    brief = Path(__file__).with_name("devpod-agents.md").read_text()
    return brief.format(
        profile=profile,
        arn=arn,
        lake_write=re.search(r"`AWS_PROFILE=(mlducklake-[\w-]+)`", source)[1],
        lake_refused=re.search(r"The default `([\w-]+)` role is refused", source)[1],
    ), reference


def prepare_view(home, shared):
    """Build a local view before switching ~/.agents. Never write through it."""
    view = home / VIEW
    if view.resolve() != view or shared.is_symlink():
        raise ValueError("Expected a local instruction directory and real state root")
    view.mkdir(mode=0o700, parents=True, exist_ok=True)
    source = shared / "AGENTS.md"
    if source.is_symlink():
        raise ValueError(f"Review linked instructions: {source}")
    brief, reference = instructions(source.read_text())
    # First setup may precede the skills installers. Never leave dangling
    # directory links that would break their mkdir(exist_ok=True).
    for item in shared.iterdir():
        if item == source:
            continue
        link = view / item.name
        if link.is_symlink() and link.readlink() == item:
            continue
        link.symlink_to(item)
    files = {view / "AGENTS.md": brief, view / "devpod-reference.md": reference}
    manifest = view.parent / "devpod-agents.sha256"
    if manifest.is_symlink():
        raise ValueError(f"Unexpected manifest link: {manifest}")
    previous = manifest.read_bytes() if manifest.exists() else None
    known = json.loads(previous) if previous else {}
    updates = {}
    for path, text in files.items():
        if path.is_symlink():
            raise ValueError(f"Unexpected instruction link: {path}")
        old = path.read_bytes() if path.exists() else None
        if (
            old is not None
            and old != text.encode()
            and (hashlib.sha256(old).hexdigest() != known.get(path.name))
        ):
            raise ValueError(f"Preserve local edits before updating {path}")
        updates[path] = old
    for path, old in updates.items():
        replace(path, files[path].encode(), old)
    hashes = {p.name: hashlib.sha256(t.encode()).hexdigest() for p, t in files.items()}
    replace(manifest, json.dumps(hashes).encode(), previous)
    return view


def activate(home, shared):
    link = home / ".agents"
    if not (home / VIEW).exists():
        # A pristine home has only the generic seed. Let installers create
        # their shared directories normally until there is policy to project.
        source = (shared / "AGENTS.md").read_text()
        if (
            instructions(source) == (source, source)
            and link.resolve() == shared.resolve()
        ):
            return
    view = prepare_view(home, shared)
    if link.is_symlink() and link.readlink() == view:
        return
    if link.is_symlink() and link.resolve() != shared.resolve():
        raise ValueError(f"Unexpected agent root: {link}")
    if not link.is_symlink():
        link.symlink_to(view)
        return
    with tempfile.TemporaryDirectory(dir=home) as directory:
        pending = Path(directory) / "agents"
        pending.symlink_to(view)
        pending.replace(link)


def configure_bot(home, env, root):
    """Run after restore. A fresh profile may have no Bot until a later apply."""
    bots = home / ".orca/bots"
    if not active(home, env, root) or bots.resolve() != bots or not bots.is_dir():
        return
    for bot in bots.glob("mldatakit-*"):
        try:
            merge_bot(bot)
        except (OSError, ValueError, TypeError) as exc:
            # A malformed/restoring profile must not block server startup.
            print(
                f"Skipped Bot settings at {bot}: {type(exc).__name__}", file=sys.stderr
            )


def merge_bot(bot):
    meta = bot / "bot.json"
    if bot.is_symlink() or meta.is_symlink() or not meta.is_file():
        return
    info = json.loads(meta.read_text())
    if (
        not isinstance(info, dict)
        or info.get("name") != "mldatakit"
        or info.get("agent") != "claude"
        or not info.get("id")
        or bot.name != f"mldatakit-{info['id']}"
    ):
        return
    folder = bot / ".claude"
    if folder.is_symlink():
        raise ValueError(f"Unexpected settings link: {folder}")
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / "settings.local.json"
    if path.is_symlink():
        raise ValueError(f"Unexpected settings link: {path}")
    raw = path.read_bytes() if path.exists() else None
    data = json.loads(raw) if raw is not None else {}
    if not isinstance(data, dict):
        raise TypeError(f"Invalid Claude settings: {path}")
    if data.get("skillListingMaxDescChars") != 200:
        data["skillListingMaxDescChars"] = 200
        replace(
            path,
            (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode(),
            raw,
        )


if __name__ == "__main__":
    print(__doc__)
