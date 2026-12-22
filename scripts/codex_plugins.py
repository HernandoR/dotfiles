#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["tomlkit>=0.13,<1"]
# ///
"""Configure an existing Codex. Never scan or upload historical sessions here."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import tomlkit

import agents

HOME = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
CONFIG = HOME / "config.toml"
CACHE = HOME / "plugins/cache"
BUNDLED = Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex")
NMEM = "nowledge-mem@nowledge-community"
# Reviewed 0.1.79 capture declarations and bundle. Changes require fresh review.
CONTENT = "sha256:05b002b4e34b2549f7da0312c8a312f7192d57209635eb816529cdc5d007c989"
CAPTURE = {
    "stop:0:0": "sha256:64237b1adc276096206540e25a04ba426a06d0897a5a589fcc546959569e951e",
    "session_end:0:0": "sha256:5fe4dcfb21fdc20a007ee727b14efe32e0e81890aa8559308a3f485edf4a5fcd",
}


# Hook indices belong to the reviewed 0.1.79 bundle. Leave Bridge alone.
CONTEXT = ("session_start:0:0", "subagent_start:0:0", "user_prompt_submit:0:0")


def configure(flags, capture=False):
    """Change only selected leaves. Keep the user's other settings and comments."""
    original = CONFIG.read_text()
    doc = tomlkit.parse(original)
    for name, enabled in flags.items():
        doc["plugins"][name]["enabled"] = enabled
    if capture:
        states = doc["hooks"]["state"]
        for suffix in CONTEXT:
            states[f"{NMEM}:hooks/hooks.json:{suffix}"]["enabled"] = False
        for suffix, digest in CAPTURE.items():
            state = states[f"{NMEM}:hooks/hooks.json:{suffix}"]
            state["enabled"] = True
            state["trusted_hash"] = digest
            state["trusted_content_hash"] = CONTENT
    updated = tomlkit.dumps(doc)
    if updated == original:
        return
    with tempfile.NamedTemporaryFile(dir=CONFIG.parent, mode="w", delete=False) as f:
        f.write(updated)
    tmp = Path(f.name)
    try:
        if CONFIG.read_text() != original:
            raise RuntimeError("Codex settings changed during setup; retry")
        tmp.replace(CONFIG.resolve())
    finally:
        tmp.unlink(missing_ok=True)


def seed_openviking():
    """Seed Codex tuning only for an installed plugin. Keep credentials separate."""
    if not any((CACHE / "openviking/openviking-memory").glob("*/.codex-plugin/plugin.json")):
        return
    path = Path.home() / ".openviking/ov.conf"
    if path.exists() or path.is_symlink():
        return
    settings = {
        "autoCapture": True, "autoRecall": False, "noAutoInject": True,
        "skillCatalog": False, "resumeArchiveInject": False,
        "sessionHistoryPointer": False, "usageView": "off",
    }
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.open("x") as stream:
        json.dump({"codex": settings}, stream, indent=2)
        stream.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nmem-only", action="store_true")
    args = parser.parse_args()
    cli = shutil.which("codex") or BUNDLED
    if not os.access(cli, os.X_OK):
        return
    if args.nmem_only and not (os.environ.get("NMEM_API_KEY") or os.environ.get("NMEM_OPT_OUT")):
        return

    def run(*cmd, **opts):
        return subprocess.run([cli, *cmd], check=True, stdin=subprocess.DEVNULL,
                              timeout=120, **opts)

    markets = {m["name"] for m in json.loads(run(
        "plugin", "marketplace", "list", "--json", stdout=subprocess.PIPE
    ).stdout)["marketplaces"]}

    def install(name, source, enabled, *extra):
        plugin, market = name.split("@")
        if market not in markets:
            run("plugin", "marketplace", "add", source, *extra)
            markets.add(market)
        cache = CACHE / market / plugin
        settings = tomlkit.parse(CONFIG.read_text()).get("plugins", {}) if CONFIG.exists() else {}
        if name not in settings or not any(cache.glob("*/.*-plugin/plugin.json")):
            run("plugin", "add", name)
        configure({name: enabled})

    if os.environ.get("NMEM_OPT_OUT"):
        if CONFIG.exists() and NMEM in tomlkit.parse(CONFIG.read_text()).get("plugins", {}):
            configure({NMEM: False})
        run("mcp", "remove", "nowledge-mem")
    elif os.environ.get("NMEM_API_KEY"):
        base = os.environ.get("NMEM_API_URL") or "https://mem.lzhen.fun:9443/remote-api"
        url = base.rstrip("/").removesuffix("/mcp") + "/mcp"
        run("mcp", "add", "nowledge-mem", "--url", url, "--bearer-token-env-var", "NMEM_API_KEY")
        install(NMEM, "nowledge-co/community", True, "--sparse", ".agents",
                "--sparse", "nowledge-mem-codex-plugin")
        root = CACHE / "nowledge-community/nowledge-mem"
        setup = max(root.glob("*/scripts/install_hooks.py"), key=lambda p: p.stat().st_mtime)
        subprocess.run([sys.executable, str(setup)], stdin=subprocess.DEVNULL, check=True)
        if setup.parents[1].name == "0.1.79":
            configure({}, capture=True)
        else:
            print("Review updated Nowledge Mem capture hooks in /hooks before use.")

    if args.nmem_only:
        return
    seed_openviking()
    for market in agents.MARKETPLACES:
        if market.name not in {"astral-sh", "composio", "agent-skillset", "worktrunk"}:
            continue
        local = market.CLONES / market.name
        source = market.source
        if market.name == "worktrunk" and (local / ".agents/plugins/marketplace.json").is_file():
            source = local
        for plugin in agents.PLUGINS:
            if plugin.marketplace == market.name and plugin.agents == agents.ALL_MARKETS:
                install(plugin.qualified, source, market.name in {"astral-sh", "composio"})


if __name__ == "__main__":
    main()
