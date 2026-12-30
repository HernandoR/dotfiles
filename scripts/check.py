#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# ///
"""scripts/check.py — the repo's verification, in one command (`just check`).

There is no test framework; this is what stands in for one:

  1. the four data files parse and every entry has what the scripts need;
  2. every script compiles and answers --help;
  3. chezmoi renders the whole source tree into a scratch $HOME (no scripts, no
     externals, no network) with each known environment's data, and the results
     are checked: `zsh -n` on every zsh file, `git config --list` on the git
     config, TOML parses for the TOML files.

Exit status is non-zero on the first failure. Needs `chezmoi` and `zsh` on PATH.
"""
import os
import pathlib
import py_compile
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import tomllib

import tools

# Die quietly when stdout is closed early (`… | head`) instead of ending in a
# BrokenPipeError traceback. Full rationale in scripts/context.py.
if hasattr(signal, "SIGPIPE"):
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)

REPO = pathlib.Path(__file__).resolve().parent.parent
HOME_SRC = REPO / "home"
DATA = HOME_SRC / ".chezmoidata"
SCRIPTS = REPO / "scripts"
ENVS = {
    "default": {},
    "mewtant": {"DOTFILE_STATE_ROOT": "/fsx/hernando/dotfile_home_link_src", "DOTFILE_NETWORK_ENV": "CN"},
    "ec2-wo-fsx": {"DOTFILE_STATE_ROOT": "/home/ec2-user/dotfile_home"},
}
MANAGERS = ("brew", "apt", "dnf")

failures = []


def ok(msg):
    print(f"  \033[32mok\033[0m  {msg}")


def fail(msg):
    failures.append(msg)
    print(f"  \033[31mFAIL\033[0m {msg}")


def check_data():
    print("data files")
    env = tomllib.loads((DATA / "envlinks.toml").read_text())["envlinks"]
    for name, e in env.get("entries", {}).items():
        if e.get("kind") not in ("dir", "file"):
            fail(f"envlinks.{name}: kind must be dir|file")
        try:
            int(e.get("mode", ""), 8)
        except ValueError:
            fail(f"envlinks.{name}: mode must be octal text")
        if e.get("seed") and e.get("kind") != "file":
            fail(f"envlinks.{name}: seed on a dir entry")
        if e.get("target", "").startswith("/"):
            fail(f"envlinks.{name}: target must be relative to the state root")
    for name, l in env.get("links", {}).items():
        if "home_target" in l:
            target = pathlib.Path(l["home_target"])
            if "target" in l or target.is_absolute() or not target.parts or ".." in target.parts:
                fail(f"envlinks.links.{name}: expected one target under HOME")
        elif not l.get("target", "").startswith("/"):
            fail(f"envlinks.links.{name}: target must be absolute")
    ok(f"envlinks.toml: {len(env.get('entries', {}))} entries, {len(env.get('links', {}))} plain links")

    mise = tomllib.loads((DATA / "mise.toml").read_text())["mise"]
    for k, v in {**mise.get("tools", {}), **mise.get("linux_tools", {})}.items():
        if isinstance(v, dict) and "version" not in v:
            fail(f"mise.tools.{k}: table form needs a version")
    if not isinstance(mise.get("system_links", False), bool):
        # setup.py reads it as a truth value, so a string "false" would switch it on.
        fail("mise.system_links: must be true or false")
    ok(f"mise.toml: {len(mise.get('tools', {}))} tools (+{len(mise.get('linux_tools', {}))} linux-only)")

    rex = tomllib.loads((DATA / "rex.toml").read_text())["rex"]
    if not rex["installer"].startswith("https://") or "--user" not in rex["args"]:
        fail("rex.toml: expected HTTPS installer and user-scoped installation")
    else:
        ok("rex.toml: user-scoped installer")

    node = tomllib.loads((DATA / "node.toml").read_text())["node"]
    if not node.get("version") or not isinstance(node.get("globals"), list):
        fail("node.toml: needs version and a globals list")
    ok(f"node.toml: Node {node.get('version')}, {len(node.get('globals', []))} globals")

    pkgs = tomllib.loads((DATA / "packages.toml").read_text())["packages"]
    names = [p["name"] for p in pkgs]
    if len(set(names)) != len(names):
        fail("packages.toml: duplicate names")
    for p in pkgs:
        if not any(p.get(m) for m in MANAGERS) and not p.get("mise"):
            fail(f"packages.{p['name']}: no backend at all")
        if p.get("only") not in (None, "linux", "darwin"):
            fail(f"packages.{p['name']}: only must be linux|darwin")
        if p.get("probe_darwin") and not isinstance(p["probe_darwin"], list):
            fail(f"packages.{p['name']}: probe_darwin must be a list of paths")
        missing = [m for m in MANAGERS if m not in p]
        if missing:
            fail(f"packages.{p['name']}: say \"\" explicitly for {', '.join(missing)}")
    ok(f"packages.toml: {len(pkgs)} packages")

    rime = tomllib.loads((DATA / "rime.toml").read_text()).get("rime", {})
    for key in ("base_url", "base_sha256", "version"):
        if not rime.get(key):
            fail(f"rime.toml: missing {key}")
    if rime.get("base_sha256") and not re.fullmatch(r"[0-9a-f]{64}", rime["base_sha256"]):
        fail("rime.toml: base_sha256 must be a SHA-256 hex digest")
    ok("rime.toml: pinned Rime scheme and dictionaries")

    lark = tomllib.loads((DATA / "lark.toml").read_text()).get("lark", {})
    scopes = lark.get("scopes", [])
    if not (lark.get("brand") and lark.get("lang") and scopes):
        fail("lark.toml: needs brand, lang and a scopes list")
    if len(set(scopes)) != len(scopes):
        fail("lark.toml: duplicate scopes")
    bad = [s for s in scopes if not re.fullmatch(r"[\w.]+(:[\w.]+)*", s)]
    if bad:
        fail(f"lark.toml: malformed scopes: {', '.join(bad)}")
    ok(f"lark.toml: {len(scopes)} allowed user scopes")

    orca = tomllib.loads((DATA / "orca.toml").read_text()).get("orca", {})
    prefs = orca.get("preferences", {})
    disabled = prefs.get("disabledTuiAgents", [])
    if set(prefs) != {"disabledTuiAgents", "agentDefaultSurface"} or not isinstance(disabled, list):
        fail("orca.toml: expected disabledTuiAgents list and agentDefaultSurface")
    else:
        mise_orca = tomllib.loads((DATA / "mise.toml").read_text()).get("orca", {}).get("mise", {})
        npm_orca = tomllib.loads((DATA / "node.toml").read_text()).get("orca", {}).get("npm", {})
        managed = {"claude"} | {("antigravity" if k == "agy" else k) for k in (*mise_orca, *npm_orca)}
        conflicts = sorted(managed.intersection(disabled))
        if conflicts:
            fail(f"orca.toml: managed agents disabled: {', '.join(conflicts)}")
        else:
            ok(f"orca.toml: {len(disabled)} disabled agents (claude and managed server CLIs enabled)")


def check_scripts():
    print("scripts")
    for path in sorted(SCRIPTS.glob("*.py")):
        try:
            py_compile.compile(str(path), doraise=True)
        except py_compile.PyCompileError as exc:
            fail(f"{path.name}: {exc}")
            continue
        if path.name in ("brew_cask_install.py", "check.py"):
            ok(f"{path.name} compiles")
            continue
        res = subprocess.run(["uv", "run", "--script", str(path), "--help"], capture_output=True, text=True)
        if res.returncode != 0:
            fail(f"{path.name} --help: {res.stderr.strip().splitlines()[-1:]}")
        else:
            ok(f"{path.name} compiles and answers --help")
    for path in sorted(SCRIPTS.glob("*.sh")):
        res = subprocess.run(["sh", "-n", str(path)], capture_output=True, text=True)
        (ok if res.returncode == 0 else fail)(f"{path.name} sh -n" + ("" if res.returncode == 0 else f": {res.stderr.strip()}"))


def check_bootstrap_contract():
    print("bootstrap contracts")
    prelude = (SCRIPTS / "uv-bootstrap.sh").read_text()
    match = re.search(r'^DECLARED_TOOLS="([^"]*)"$', prelude, re.M)
    declared = set(match.group(1).split()) if match else set()
    if declared != set(tools.TOOLS):
        fail(f"uv-bootstrap.sh DECLARED_TOOLS {sorted(declared)} != tools.py TOOLS {sorted(tools.TOOLS)}")
    else:
        ok("uv-bootstrap.sh tool list matches tools.py")
    if "ensure_brew_path" not in prelude or "shellenv" not in prelude:
        fail("uv-bootstrap.sh: missing shared brew PATH helper")
    else:
        ok("uv-bootstrap.sh normalizes brew PATH")

    before = sorted(HOME_SRC.joinpath(".chezmoiscripts").glob("run_before_*.sh.tmpl"))
    names = [p.name for p in before]
    if "run_before_05-tools.sh.tmpl" not in names:
        fail("missing run_before_05-tools.sh.tmpl")
    else:
        too_early = [
            path.name for path in before
            if path.name != "run_before_05-tools.sh.tmpl"
            and "uv " in path.read_text()
            and path.name < "run_before_05-tools.sh.tmpl"
        ]
        for name in too_early:
            fail(f"{name}: invokes uv before the tools phase")
        if not too_early:
            ok("run_before tool ordering")

    for name in ("run_onchange_after_20-packages.sh.tmpl", "run_onchange_after_25-fonts.sh.tmpl"):
        text = (HOME_SRC / ".chezmoiscripts" / name).read_text()
        if "uv-bootstrap.sh" not in text or "ensure_brew_path" not in text:
            fail(f"{name}: must use the shared brew PATH helper")
        else:
            ok(f"{name}: uses shared brew PATH helper")

    finalizer = HOME_SRC / ".chezmoiscripts" / "run_after_99-first-apply-stamp.sh.tmpl"
    text = finalizer.read_text() if finalizer.exists() else ""
    if "first-apply.pending" not in text or "first-apply.done" not in text or "mv " not in text:
        fail("first-apply finalizer must promote pending to done")
    else:
        ok("first-apply finalizer promotes pending to done")


def check_render():
    print("chezmoi render")
    if not shutil.which("chezmoi"):
        fail("chezmoi not on PATH")
        return
    for env_name, extra in ENVS.items():
        with tempfile.TemporaryDirectory() as tmp:
            dest = pathlib.Path(tmp) / "home"
            dest.mkdir()
            cfg = pathlib.Path(tmp) / "chezmoi.toml"
            env = {**os.environ, "DOTFILE_ENV": env_name, "DOTFILE_AGENTS": "all",
                   "DOTFILE_SYSTEM_COMPONENTS": "default", **extra}
            env.setdefault("DOTFILE_NETWORK_ENV", "")
            base = ["chezmoi", "--source", str(REPO), "--destination", str(dest), "--config", str(cfg)]
            res = subprocess.run([*base, "init"], env=env, capture_output=True, text=True)
            if res.returncode != 0:
                fail(f"[{env_name}] chezmoi init: {res.stderr.strip()}")
                continue
            res = subprocess.run([*base, "apply", "--exclude", "scripts,externals"], env=env,
                                 capture_output=True, text=True)
            if res.returncode != 0:
                fail(f"[{env_name}] chezmoi apply: {res.stderr.strip()}")
                continue
            rendered = sorted(p.relative_to(dest) for p in dest.rglob("*") if p.is_file())
            ok(f"[{env_name}] rendered {len(rendered)} files")
            for rel in rendered:
                p = dest / rel
                if rel.suffix == ".zsh" or rel.name in (".zshenv", ".zprofile", ".zshrc", ".exports", ".path"):
                    r = subprocess.run(["zsh", "-n", str(p)], capture_output=True, text=True)
                    (ok if r.returncode == 0 else fail)(f"[{env_name}] zsh -n {rel}" + ("" if r.returncode == 0 else f": {r.stderr.strip()}"))
                elif rel.suffix == ".toml":
                    try:
                        tomllib.loads(p.read_text())
                        ok(f"[{env_name}] toml {rel}")
                    except tomllib.TOMLDecodeError as exc:
                        fail(f"[{env_name}] toml {rel}: {exc}")
                elif rel == pathlib.Path(".config/git/config"):
                    r = subprocess.run(["git", "config", "--file", str(p), "--list"], capture_output=True, text=True)
                    (ok if r.returncode == 0 else fail)(f"[{env_name}] git config {rel}" + ("" if r.returncode == 0 else f": {r.stderr.strip()}"))
            text = (dest / ".exports").read_text()
            want = extra.get("DOTFILE_STATE_ROOT", str(pathlib.Path.home() / "dotfile_home"))
            (ok if want in text else fail)(f"[{env_name}] .exports carries stateRoot {want}")
            # the scripts chezmoi would run must render too
            res = subprocess.run([*base, "apply", "--dry-run", "--verbose", "--include", "scripts"],
                                 env=env, capture_output=True, text=True)
            (ok if res.returncode == 0 else fail)(f"[{env_name}] run_ scripts render" + ("" if res.returncode == 0 else f": {res.stderr.strip()}"))


def check_instruction_links():
    with tempfile.TemporaryDirectory() as tmp:
        home = pathlib.Path(tmp)
        state = home / "state"
        source = home / ".agents/AGENTS.md"
        entry = home / "AGENTS.md"
        codex = home / ".codex/AGENTS.md"

        def apply(*args):
            subprocess.run([sys.executable, str(SCRIPTS / "env_links.py"),
                            "--state-root", str(state), "--env", "default", *args],
                           env={**os.environ, "HOME": tmp}, check=True, stdout=subprocess.DEVNULL)

        apply("--dry-run")
        if list(home.iterdir()):
            fail("instruction dry run wrote files")
        source.parent.mkdir()
        source.write_text("owner rules")
        apply()
        if (os.readlink(entry) != ".agents/AGENTS.md" or
                os.readlink(codex) != "../.agents/AGENTS.md" or
                entry.read_text() != "owner rules" or not codex.samefile(source)):
            fail("shared instruction migration")
        before = codex.lstat()
        apply()
        if before != codex.lstat():
            fail("instruction link changed on repeat apply")
        entry.unlink()
        codex.unlink()
        codex.symlink_to("missing")
        apply()
        if not entry.samefile(source) or not codex.samefile(source):
            fail("missing or stale instruction links")
        codex.unlink()
        codex.write_text("local rules")
        apply()
        if codex.read_text() != "local rules" or source.read_text() != "owner rules":
            fail("instruction conflict lost content")
        source.unlink()
        apply()
        if not entry.read_text().strip():
            fail("missing instruction seed")
        ok("shared instruction links, migration, repair and conflict handling")


def check_devpod():
    import json
    from unittest.mock import patch

    import devpod
    import orca_server

    with tempfile.TemporaryDirectory() as tmp:
        home = pathlib.Path(tmp).resolve()
        state = home / "state"
        shared = state / ".agents"
        shared.mkdir(parents=True)
        (home / ".jc_env.sh").touch()
        (home / ".agents").symlink_to(shared)
        (shared / "skills").mkdir()
        source = shared / "AGENTS.md"
        source.write_text("owner instructions\n")
        devpod.activate(home, shared)
        if (home / ".agents").resolve() != shared:
            fail("generic instruction seed should remain shared")
        original = "owner instructions\n- hp-dagster\n- dagster-hp\nkeep this rule\n"
        source.write_text(original)
        devpod.activate(home, shared)
        before = (home / ".agents").lstat()
        devpod.activate(home, shared)
        if (before != (home / ".agents").lstat() or source.read_text() != original
                or (home / ".agents/AGENTS.md").read_text() != "owner instructions\nkeep this rule\n"
                or not (home / ".agents/skills").samefile(shared / "skills")):
            fail("DevPod view changed shared content or lost owner rules")
        profile = home / ".orca"
        root = pathlib.Path("/fsx/test")
        with (patch.object(devpod.platform, "system", return_value="Linux"),
              patch.object(devpod.platform, "node", return_value="test-dev-pod1"),
              patch.object(orca_server, "ORCA", profile)):
            devpod.configure_bot(home, "mewtant", root)
            if profile.exists():
                fail("created a phantom profile")
            snap = state / orca_server.SNAPSHOTS[0]
            db = snap / "profiles/test/profile-state.db"
            db.parent.mkdir(parents=True)
            db.touch()
            (snap / "orca-profile-index.json").write_text("{}")
            bot = pathlib.Path("bots/mldatakit-fixture")
            (snap / bot).mkdir(parents=True)
            (snap / bot / "bot.json").write_text(json.dumps(
                {"id": "fixture", "name": "mldatakit", "agent": "claude"}))
            orca_server.restore_profile(state)
            settings = profile / bot / ".claude/settings.local.json"
            wrong = profile / "bots/mldatakit-mismatch"
            wrong.mkdir()
            (wrong / "bot.json").write_bytes((profile / bot / "bot.json").read_bytes())
            (profile / "bots/mldatakit-linked").symlink_to(profile / bot)
            devpod.configure_bot(home, "default", root)
            devpod.configure_bot(home, "mewtant", state)
            with patch.object(devpod.platform, "system", return_value="Darwin"):
                devpod.configure_bot(home, "mewtant", root)
            if settings.exists():
                fail("non-DevPod settings changed")
            devpod.configure_bot(home, "mewtant", root)
            if (wrong / ".claude").exists():
                fail("Bot identity mismatch was ignored")
            if json.loads(settings.read_text()) != {"skillListingMaxDescChars": 200}:
                fail("fresh Bot did not get exactly the description limit")
            settings.write_text('{"env":{"keep":"yes"},"skillListingMaxDescChars":300}')
            settings.chmod(0o640)
            devpod.configure_bot(home, "mewtant", root)
            before = settings.stat()
            devpod.configure_bot(home, "mewtant", root)
            if (settings.stat() != before or before.st_mode & 0o777 != 0o640
                    or json.loads(settings.read_text()) != {
                        "env": {"keep": "yes"}, "skillListingMaxDescChars": 200}):
                fail("Bot settings merge, mode or idempotence")
        ok("DevPod instruction view and Bot restore, merge, repeat and host gates")


def main():
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(__doc__.strip())
        return
    check_data()
    check_scripts()
    check_bootstrap_contract()
    check_instruction_links()
    check_devpod()
    check_render()
    print()
    if failures:
        print(f"\033[31m{len(failures)} check(s) failed\033[0m")
        sys.exit(1)
    print("\033[32mall checks passed\033[0m")


if __name__ == "__main__":
    main()
