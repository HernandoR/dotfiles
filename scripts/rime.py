#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# ///
"""Install the pinned Rime scheme and dictionaries for Squirrel."""
import argparse
import hashlib
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
import zipfile

if hasattr(signal, "SIGPIPE"):
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)

REPO = pathlib.Path(__file__).resolve().parent.parent
DATA = REPO / "home" / ".chezmoidata" / "rime.toml"
SOURCE = REPO / "rime"


def log(message):
    print(f"\033[1;34m==>\033[0m rime: {message}", flush=True)


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def fetch(url, expected, destination):
    urllib.request.urlretrieve(url, destination)
    actual = digest(destination)
    if actual != expected:
        raise RuntimeError(f"{destination.name}: SHA-256 {actual} != expected {expected}")


def extract_archive(archive, target):
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            path = pathlib.PurePosixPath(member.filename)
            if path.is_absolute() or ".." in path.parts:
                raise RuntimeError(f"unsafe path in Rime archive: {member.filename}")
            destination = target.joinpath(*path.parts)
            if member.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            # Refresh release-owned assets on a version change, but leave
            # generated state and any user customizations in place.
            preserve = (
                path.parts[0] in {"build", "custom"}
                or path.parts[0].endswith(".userdb")
                or path.name in {"user.yaml", "installation.yaml", ".DS_Store"}
                or path.name.endswith(".custom.yaml")
            )
            if preserve and destination.exists():
                continue
            with bundle.open(member) as source, destination.open("wb") as output:
                shutil.copyfileobj(source, output)


def prune_radical_dict(target):
    """Drop character-assembly entries a normal font cannot render.

    rime-radical-pinyin lists ~132k characters, most in CJK Extension B and
    beyond (U+20000+). A bare `uUb` therefore fills the candidate window with
    tofu boxes. Keep only CJK Unified Ideographs (U+4E00-U+9FFF): ~39k common
    characters, which still covers the assembly use case.
    """
    path = target / "radical_pinyin.dict.yaml"
    if not path.exists():
        return
    kept, dropped, header_open = [], 0, False
    for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        stripped = line.strip()
        # Everything between "---" and "..." is the YAML header (name, version,
        # sort); it must survive untouched.
        if stripped in {"---", "..."}:
            header_open = stripped == "---"
            kept.append(line)
            continue
        body = line.split("\t", 1)[0]
        if header_open or line.startswith("#") or not stripped:
            kept.append(line)
        elif all("\u4e00" <= char <= "\u9fff" for char in body):
            kept.append(line)
        else:
            dropped += 1
    if dropped:
        path.write_text("".join(kept), encoding="utf-8")
        log(f"pruned {dropped} unrenderable entries from radical_pinyin.dict.yaml")


def copy_if_changed(source, destination):
    if not destination.exists() or source.read_bytes() != destination.read_bytes():
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-root", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--plan", action="store_true")
    args = parser.parse_args()
    if sys.platform != "darwin":
        if args.plan:
            print("skip\trime: macOS only")
        return

    config = tomllib.loads(DATA.read_text())["rime"]
    target = pathlib.Path(args.state_root) / "Library" / "Rime"
    marker = target / ".dotfiles-rime-version"
    needs_assets = not marker.exists() or marker.read_text().strip() != config["version"]
    # Everything under rime/ is ours to sync: the *.custom.yaml patches and the
    # user-level files they point at (custom_phrase.txt).
    custom = sorted(path for path in SOURCE.iterdir() if path.suffix in {".yaml", ".txt"})
    if args.plan:
        if needs_assets:
            print(f"install\tRime: {config['version']} (scheme + dictionaries)")
        for path in custom:
            print(f"config\tRime: sync {path.name}")
        return
    if args.dry_run:
        if needs_assets:
            log(f"would install {config['version']} into {target}")
        return

    target.mkdir(parents=True, exist_ok=True)
    if needs_assets:
        with tempfile.TemporaryDirectory(prefix="dotfiles-rime-") as tmp:
            tmpdir = pathlib.Path(tmp)
            archive = tmpdir / "rime-ice.zip"
            log(f"downloading and verifying {config['version']}")
            fetch(config["base_url"], config["base_sha256"], archive)
            extract_archive(archive, target)
        prune_radical_dict(target)
        marker.write_text(config["version"] + "\n")
    changed = needs_assets
    for path in custom:
        if copy_if_changed(path, target / path.name):
            changed = True
    squirrel = pathlib.Path("/Library/Input Methods/Squirrel.app/Contents/MacOS/Squirrel")
    if changed and squirrel.exists():
        subprocess.run([str(squirrel), "--reload"], check=False)
        log(f"ready at {target}; reloaded Squirrel")
    else:
        log(f"ready at {target}; restart Squirrel or choose Deploy")


if __name__ == "__main__":
    main()
