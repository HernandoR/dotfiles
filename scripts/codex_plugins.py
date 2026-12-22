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
import tempfile

import tomlkit

import agents
import openviking

HOME = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
CONFIG = HOME / "config.toml"
CACHE = HOME / "plugins/cache"
BUNDLED = Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex")


def configure(flags, memory=False):
    """Keep unrelated plugins, settings and comments."""
    original = CONFIG.read_text()
    doc = tomlkit.parse(original)
    for name, enabled in flags.items():
        doc["plugins"][name]["enabled"] = enabled
    if memory:
        if openviking.LEGACY in doc["plugins"]:
            doc["plugins"][openviking.LEGACY]["enabled"] = False
        doc.get("mcp_servers", {}).pop("nowledge-mem", None)
        states = doc.get("hooks", {}).get("state", {})
        for key in list(states):
            if key.startswith(openviking.LEGACY + ":"):
                del states[key]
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--memory-only", action="store_true")
    args = parser.parse_args()
    ready = openviking.provision()
    if args.memory_only and not ready:
        raise SystemExit(1)
    cli = shutil.which("codex") or BUNDLED
    if not os.access(cli, os.X_OK):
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

    if ready:
        install(openviking.PLUGIN, openviking.SOURCE, True)
        configure({}, memory=True)
    if args.memory_only:
        return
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
