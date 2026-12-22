"""Configure OpenViking capture and recall for clients without importing transcripts."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HOME = Path.home()
STATE = HOME / ".openviking"
REV = "4c89d9c462d660531f32dc5347deac2610918111"
SOURCE = "https://docs.openviking.ai/dl/plugins/memory-plugins.git"
BUNDLE = STATE / ("plugins-" + REV[:7])
PLUGIN = "openviking-memory@openviking"
POLICY = dict(autoCapture=True, autoRecall=True, noAutoInject=True, skillCatalog=False,
              resumeArchiveInject=False, sessionHistoryPointer=False, usageView="off",
              takeoverEnabled=False)


def run(*args):
    return subprocess.run(args, stdin=subprocess.DEVNULL, timeout=180, check=True,
                          stdout=subprocess.PIPE, text=True).stdout


def read(path):
    return json.loads(path.read_text()) if path.exists() else {}


def update(path, edit):
    path = path.resolve()
    original = path.read_text() if path.exists() else "{}"
    data = json.loads(original)
    edit(data)
    if data == json.loads(original):
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    tmp = Path(f.name)
    try:
        if path.exists() and path.read_text() != original:
            raise RuntimeError(f"Concurrent edit to {path}")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def configure_hooks(data):
    for host in ("codex", "claude_code", "pi"):
        data.setdefault(host, {}).update(POLICY)


def provision():
    url = os.environ.get("OPENVIKING_URL")
    key = os.environ.get("OPENVIKING_API_KEY")
    if not (url and key):
        print("OpenViking pending. Set OPENVIKING_API_KEY and reload your login shell.")
        return False
    STATE.mkdir(mode=0o700, exist_ok=True)
    # The CLI requires a config file and expands environment references itself.
    path = STATE / "ovcli.conf"
    refs = {"url": "${OPENVIKING_URL}", "api_key": "${OPENVIKING_API_KEY}"}
    client = read(path)
    if any(client.get(k) not in (None, "", refs[k], value)
           for k, value in (("url", url), ("api_key", key))):
        print("OpenViking pending. Resolve conflicting credentials in ovcli.conf.")
        return False
    update(path, lambda data: data.update(refs))
    if not (STATE / "ovcli.settings.conf").exists():
        update(STATE / "ovcli.settings.conf", lambda d: d.update(language="zh-CN"))
    if not json.loads(run("ov", "session", "list", "-o", "json"))["ok"]:
        raise RuntimeError("OpenViking account check failed")
    update(STATE / "ov.conf", configure_hooks)
    if not (shutil.which("claude") or shutil.which("pi")):
        return True
    # The upstream HTTP repository cannot serve the shallow clone Claude requests.
    if not BUNDLE.exists():
        with tempfile.TemporaryDirectory(dir=STATE) as staging:
            run("git", "clone", "--quiet", SOURCE, staging)
            run("git", "-C", staging, "checkout", "--quiet", "--detach", REV)
            Path(staging).rename(BUNDLE)
    if run("git", "-C", BUNDLE, "rev-parse", "HEAD").strip() != REV:
        raise RuntimeError("Unexpected OpenViking revision")
    if shutil.which("claude"):
        plugins = HOME / ".claude/plugins"
        markets = read(plugins / "known_marketplaces.json")
        if "openviking" not in markets:
            run("claude", "plugin", "marketplace", "add", BUNDLE)
        if PLUGIN not in read(plugins / "installed_plugins.json").get("plugins", {}):
            run("claude", "plugin", "install", PLUGIN, "--scope", "user")
        settings = HOME / ".claude/settings.json"
        if not read(settings).get("enabledPlugins", {}).get(PLUGIN):
            run("claude", "plugin", "enable", PLUGIN, "--scope", "user")
    if shutil.which("pi"):
        extension = BUNDLE / "pi-coding-agent-extension"
        if not (extension / "node_modules/@modelcontextprotocol/client").is_dir():
            run("npm", "ci", "--prefix", extension, "--omit=dev", "--ignore-scripts",
                "--no-audit", "--no-fund")
        root = HOME / ".pi/agent"
        link = root / "extensions/openviking"
        link.parent.mkdir(parents=True, exist_ok=True)
        if link.resolve() != extension.resolve():
            link.symlink_to(extension, target_is_directory=True)

        def retire_pi(data):
            if "packages" in data:
                data["packages"] = [p for p in data["packages"] if p != "npm:pi-memory"]

        update(root / "settings.json", retire_pi)
    return True


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    raise SystemExit(0 if provision() else 1)
