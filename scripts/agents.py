#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# ///
"""The multi-agent capability manifest and its per-agent projection (ADR-0011,
ADR-0012).

Two CLI agents are provisioned from this one file: **Claude Code** and **pi**.
**DSH** (DeepSeek Harness) is the owner's harness and needs no projection — it
reads the shared instruction and skills roots directly, which is also why it
never appears in the tables below. ADR-0011 partitions configuration into three
planes and treats each differently — this module implements ① and ②, and touches
③ only as a seed: pi's settings because ADR-0012 says so explicitly, and two
Claude leaves (``env.CLAUDE_CODE_SHELL``, ``env.CLAUDE_ENV_FILE``; ADR-0011
update log 2026-10-20):

- **① instruction — single-sourced.** ``~/.agents/AGENTS.md`` is the only
  instruction source. env_links.py links ~/AGENTS.md and ~/.codex/AGENTS.md to it.
  DSH loads it as its workspace instructions;
  ``~/.pi/agent/AGENTS.md`` symlinks to it; ``~/.claude/CLAUDE.md`` is a thin
  shell that imports it because Claude only discovers ``AGENTS.md`` when no
  ``CLAUDE.md`` exists. Standing rule: nothing cross-agent may be written into
  the Claude shell.
- **② capability — one manifest, projected per agent.** The ``MARKETPLACES`` /
  ``PLUGINS`` / ``MCP_SERVERS`` / ``PI_PACKAGES`` tables below are the single
  reviewed source for what the agents *have*. Claude gets its through its CLI
  (``claude plugin install``, ``claude mcp add``); pi, which has no marketplace
  CLI, gets its through two declarative files this repo owns — native
  ``~/.pi/agent/mcp.json`` and ``~/.pi/agent/claude-plugins.json``
  (``pi-claude-marketplace``'s documented user-authored desired state) and the
  ``packages`` array in pi's settings. DSH reads ``~/.agents/skills`` directly,
  so the loose-skills track reaches it with no per-agent step.
- **③ preference — not unified, and for pi seeded rather than owned.** Model,
  theme and approval policy stay per-agent. The agents rewrite their own config
  at runtime (Claude ``/model``+``/config``, pi
  ``/settings``+``/model``+``pi install``), which is why none of these files can
  be a chezmoi-managed file — a repo-owned copy is excluded by construction, not
  by preference. pi is the one exception ADR-0012 grants, and it keeps that rule's
  protection by changing the contract from *own* to **seed**: values are written
  leaf by leaf when absent and never overwritten, so runtime writes survive.

**Projection is add-only** (ADR-0011, Consequences): deleting an entry here does
not uninstall it from a machine that already applied it. That gap cost something
twice on 2026-08-28 — a retired ``agentmemory`` server still declared in
the native Pi MCP file, and a manifest six plugins and one marketplace behind the
live machine — so the files this repo *writes whole* — and its shared skills
root — now also remove names they used to declare (``RETIRED_MCP_SERVERS``,
``RETIRED_PI_PACKAGES``, ``RETIRED_SKILLS``). Anything the manifest never knew
about is still left alone.

The roster is **Claude Code + pi**, both provisioned here, with **DSH** as the
owner's harness: DSH reads the shared instruction and skills roots directly, so
it needs no entry. Existing Codex installations consume a subset of these
markets through scripts/codex_plugins.py (ADR-0011 update log).
The third slot changed occupant twice before
that, and those reasons still explain the manifest's shape:

- **pi replaced omp in the third slot (2026-08-28; ADR-0012), for
  interoperability rather than features.** omp is the richer binary: it ships MCP,
  sub-agents, memory and a browser natively, all of which upstream pi refuses by
  design. What it does not have is *presence* — it appears in no IDE plugin's or
  ACP client's supported-agent list, and its mise-installed binary cannot even be
  resolved by a process that is not an interactive zsh, because mise's shims reach
  PATH only through ``mise activate``. pi installs to ``~/.local/bin``, which is
  on ``PATH (~/.path)``. The price is that every capability omp had natively is
  now a third-party extension (``PI_PACKAGES``), and that price was accepted
  knowingly.

Memory is no longer a plane this manifest owns (2026-09-17). The local
``@modelcontextprotocol/server-memory`` knowledge graph at
``~/.agents/memory/memory.jsonl`` is retired — it read-modify-wrote the whole file
with no lock, and Claude's own auto-memory duplicated it a third time. Both are
off: the server is in ``RETIRED_MCP_SERVERS`` (so the files this repo writes whole
drop it), and Claude's auto-memory is disabled by ``CLAUDE_CODE_DISABLE_AUTO_MEMORY``
(``home/dot_exports.tmpl``). The replacement is **nmem**
(`https://mem.lzhen.fun:9443`), a hosted service, and it is NOT declared here: it
needs a per-account bearer token, which is machine-local by definition. It is wired
by the deferred post-login setup in ``scripts/setup.py`` from ``NMEM_API_KEY`` in
``~/.exports.local``, and when that token is absent nothing is written and the script says
so. The existing store file is left on disk untouched; only the declaration goes.
"""

import json
import logging
import os
import pathlib
import shutil
import sys

from managers import Script  # noqa: E402

logger = logging.getLogger("dotfiles")

HOME = pathlib.Path.home()

# --- the shared root ---------------------------------------------------------
# ~/.agents is an env link (home/.chezmoidata/envlinks.toml, scripts/env_links.py) so everything below
# lives on the persistent volume and is writable — the instruction source is a
# file the owner edits, and the skills dir is written by installers (lark-cli
# already symlinks into it).
AGENTS_DIR = HOME / ".agents"
SHARED_INSTRUCTIONS = AGENTS_DIR / "AGENTS.md"
SHARED_SKILLS = AGENTS_DIR / "skills"
# Pi 0.99.0 added native MCP and codemode support. Keep the shared MCP file as
# the canonical source and link Pi's documented user-level path to it; an
# adapter would replace the built-in support.
SHARED_MCP = AGENTS_DIR / "mcp.json"
PI_MCP = HOME / ".pi" / "agent" / "mcp.json"

# The retired local memory plane (ADR-0012, retired 2026-09-17). The store file
# ~/.agents/memory/memory.jsonl still exists on disk — nothing here deletes it —
# but no agent is pointed at it any more; see the module docstring for why and for
# what replaced it.
# Where the retired mnemopi banks were exported to.
# Read by a human or grepped by an agent; deliberately NOT auto-loaded as context.
SHARED_MEMORY_ARCHIVE = AGENTS_DIR / "memory-archive"

SHARED_INSTRUCTIONS_SEED = """\
# AGENTS.md — shared agent instructions

The single instruction source for every coding agent on this machine (ADR-0011
plane ①). DSH reads it directly as its workspace instructions; Claude Code reads
it through the `@~/.agents/AGENTS.md` import at the top of `~/.claude/CLAUDE.md`;
pi symlinks it to `~/.pi/agent/AGENTS.md`. The home and Codex entry points
(`~/AGENTS.md` and `~/.codex/AGENTS.md`) link here too.

Anything that applies to more than one agent belongs **here**. Claude-only rules
go in the `~/.claude/CLAUDE.md` shell — nothing else does.

<!-- your cross-agent rules below -->

## Memory

Search prior context only when relevant to the task. When saving a memory,
avoid duplicates and omit secrets, tokens and private messages.
"""

# --- ② the capability manifest ----------------------------------------------
# Every entry says which agents it targets and why it is where it is. Adding a
# capability is an edit here plus a commit — never a per-machine command.


class Marketplace:
    """A Claude-Code plugin marketplace (``claude plugin marketplace add``).

    ``source`` is whatever that command accepts: a ``owner/repo`` GitHub shorthand
    or a git URL.
    """

    # Where `claude plugin marketplace add` clones a marketplace. Its manifest is
    # the list an ``install_all`` marketplace is expanded from.
    CLONES = HOME / ".claude" / "plugins" / "marketplaces"

    def __init__(self, name, source, agents=("claude",), note="",
                 install_all=False, exclude=()):
        self.name = name
        self.source = source
        self.agents = tuple(agents)
        self.note = note
        # install_all: install every plugin the marketplace lists, as it lists
        # them on the day of the apply, minus ``exclude`` — and uninstall the
        # ones it no longer lists. For a marketplace whose owner curates it for
        # us (the team's own), so this repo need not mirror its plugin list.
        self.install_all = install_all
        self.exclude = tuple(exclude)

    @property
    def manifest(self):
        return self.CLONES / self.name / ".claude-plugin" / "marketplace.json"

    def listed_plugins(self):
        """Plugins this ``install_all`` marketplace wants, read from the local
        clone's manifest; None when there is no readable clone yet."""
        try:
            entries = json.loads(self.manifest.read_text())["plugins"]
            names = [e["name"] for e in entries]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return [Plugin(n, self.name, agents=self.agents, note="listed by the marketplace")
                for n in names if n not in self.exclude]


class Plugin:
    """A plugin from one of the marketplaces above, installed at user scope."""

    def __init__(self, name, marketplace, agents=("claude",), note=""):
        self.name = name
        self.marketplace = marketplace
        self.agents = tuple(agents)
        self.note = note

    @property
    def qualified(self):
        return "{}@{}".format(self.name, self.marketplace)


class McpServer:
    """An MCP server, declared once and projected to every agent that wants it.

    Either a stdio server (``command`` + ``args``) or a remote one (``url``).
    ``delegated=True`` means some other installer already writes this server into
    the agents' config and the projection must not add it a second time (codegraph
    installs itself into Claude, including Claude's auto-allow list, which we
    could not reproduce from here).
    """

    def __init__(self, name, agents, command=None, args=(), env=None, url=None,
                 delegated=False, note=""):
        self.name = name
        self.agents = tuple(agents)
        self.command = command
        self.args = list(args)
        self.env = dict(env or {})
        self.url = url
        self.delegated = delegated
        self.note = note

    def block(self):
        """The server as the standard ``mcpServers`` JSON block used by Pi."""
        if self.url:
            return {"url": self.url}
        block = {"command": self.command, "args": self.args}
        if self.env:
            block["env"] = self.env
        return block


class PiPackage:
    """One pi extension package, as `pi install` would record it in settings.json.

    ``spec`` is the verbatim source string, and it MUST carry an explicit scheme
    prefix — see the note above PI_PACKAGES for why a bare name silently installs
    nothing. ``note`` says why the package is in the set, since with pi almost every
    capability is a third-party choice that deserves a reason.
    """

    def __init__(self, spec, note=""):
        self.spec = spec
        self.note = note


# Marketplaces — every entry the reference host actually has, for both agents
# that have a marketplace mechanism. `worktrunk` and `composio` were installed by
# hand and existed nowhere in the repo; closing that drift is the whole reason
# ADR-0011 supersedes ADR-0005, so do not remove them because they look
# unfamiliar.
#
# Claude has a real CLI; pi reads marketplaces through `pi-claude-marketplace`,
# whose declarative config (~/.pi/agent/claude-plugins.json) is generated from
# these same two tables (ADR-0012). Projection is best-effort per entry, so a
# plugin one agent cannot use fails as one warning rather than as a broken run.
# An entry that genuinely cannot reach one of the two should name its agents
# explicitly rather than using this tuple, so the exception stays visible.
#
# A marketplace MUST target every agent its plugins do: pi-claude-marketplace
# resolves a plugin against the declared marketplaces and reports
# "<marketplace not declared>" otherwise.
ALL_MARKETS = ("claude", "pi")

MARKETPLACES = (
    Marketplace("agent-skillset", "hernandor/agent-skillset", agents=ALL_MARKETS,
                note="the owner's own skills: discuss / implement / dev-loop / fetch-external-knowledge"),
    Marketplace("astral-sh", "astral-sh/claude-code-plugins", agents=ALL_MARKETS,
                note="Astral's Python tooling skills (uv / ruff / ty)"),
    Marketplace("worktrunk", "max-sixty/worktrunk", agents=ALL_MARKETS,
                note="worktrunk (`wt`) worktree workflow — the CLI itself is a mise tool"),
    Marketplace("composio", "https://github.com/ComposioHQ/composio-plugin-cc.git",
                agents=ALL_MARKETS,
                note="Composio tool bridge; a git URL rather than a GitHub shorthand"),
    Marketplace("mewtant-plugins", "troph-team/mewtant-plugins", agents=ALL_MARKETS,
                install_all=True,
                note="the team's own plugins. install_all since 2026-12-18: this table "
                     "lagged the marketplace twice (four plugins found installed by hand "
                     "on 2026-08-28; hugging-face-buckets dropped upstream and still "
                     "declared here on 2026-12-17), so the marketplace is the list"),
    Marketplace("dagster", "dagster-io/skills", agents=ALL_MARKETS,
                note="Dagster's agent skills. This repo used to install the same source as a "
                     "loose skill package (`npx skills add dagster-io/skills`); it is a plugin "
                     "marketplace now, and the loose copy it leaves is a deprecation notice "
                     "that points at the `dagster` plugin (see RETIRED_SKILLS)"),
)

# Plugins, one per marketplace entry that has one. `agent-skillset` ships several
# separate plugins and there is still no bulk-install command.
PLUGINS = (
    Plugin("discuss", "agent-skillset", agents=ALL_MARKETS),
    Plugin("implement", "agent-skillset", agents=ALL_MARKETS),
    Plugin("dev-loop", "agent-skillset", agents=ALL_MARKETS,
           note="its hooks are the only non-skill content in agent-skillset; "
                "pi-claude-marketplace supports hooks only partially — expected to "
                "degrade, not a defect to chase"),
    Plugin("fetch-external-knowledge", "agent-skillset", agents=ALL_MARKETS),
    Plugin("reclaim-code-entropy", "agent-skillset", agents=ALL_MARKETS,
           note="drift found 2026-08-28: enabled on the machine, absent from this table"),
    Plugin("subagents", "agent-skillset", agents=("claude",),
           note="Claude-only model-tiered subagents: haiku-task, sonnet-dev, opus-highlevel-dev, opus-review"),
    Plugin("astral", "astral-sh", agents=ALL_MARKETS),
    Plugin("worktrunk", "worktrunk", agents=ALL_MARKETS),
    Plugin("composio", "composio", agents=ALL_MARKETS),
    # mewtant-plugins has no entries: it is install_all (see plugins_for).
    Plugin("dagster", "dagster", agents=ALL_MARKETS,
           note="Dagster's skill plus the bundled Dagster+ MCP server. Replaced the "
                "deprecated `dagster-expert` package on 2026-10-23; its skill is still "
                "invoked as `dagster-expert`, which is exactly why the loose copy has to "
                "go — two providers leave the deprecated one selectable. pi's marketplace "
                "bridge needs pi-mcp-adapter for the MCP half, so pi gets the skill only"),
    # `pyright-lsp@claude-plugins-official` is enabled on the machine and is NOT
    # here on purpose: its marketplace is a Claude *builtin*, absent from
    # extraKnownMarketplaces, so there is nothing for the pi projection to add it
    # from. Recording the exception beats silently dropping it.
)

# --- the loose-skills track (`npx skills`) -----------------------------------
# Skill collections that are NOT Claude-plugin marketplaces — nothing to `claude
# plugin install` — arrive through the vendor-neutral skills CLI
# (vercel-labs/skills) instead. A global install writes ONE canonical copy per
# skill into ~/.agents/skills/<name> — exactly SHARED_SKILLS, the Tier-B
# env-linked root this repo already declares — and symlinks it into each named
# agent's own skills dir. pi reads ~/.agents/skills natively (its per-agent dir
# is a link onto the same root, so the symlink step degrades to a copy-in-place);
# DSH reads it directly, so the canonical copy reaches it with no extra step.
# Claude gets real per-skill links in ~/.claude/skills.
#
# This track is for skills-only sources. Anything that is ALSO a plugin
# (agent-skillset, astral-sh, …) stays on the marketplace track above — a loose
# copy in the shared root would shadow the plugin copy for every agent that
# reads ~/.agents/skills natively.


class SkillPackage:
    """One skills-CLI package (`npx skills add <source>`), installed globally
    for the agents named. ``source`` is what the CLI accepts: an ``owner/repo``
    GitHub shorthand or a git URL."""

    def __init__(self, source, agents, note=""):
        self.source = source
        self.agents = tuple(agents)
        self.note = note


# dotfiles agent id -> skills-CLI agent name (`--agent`). DSH reads the shared
# root directly, so it needs no name here.
SKILLS_CLI_AGENT_NAMES = {"claude": "claude-code", "pi": "pi"}

SKILL_PACKAGES = (
    SkillPackage("cathrynlavery/diagram-design", agents=("claude", "pi"),
                 note="diagram design skills"),
)

# Skills this repo used to install through `npx skills` and no longer does. The
# skills track has the same add-only gap as the rest of the projection: dropping
# a package from SKILL_PACKAGES leaves its canonical copy in SHARED_SKILLS on
# every machine that already applied it. `dagster-expert` retired on 2026-10-23
# because its source (dagster-io/skills) is a plugin marketplace now and the
# `dagster` plugin carries the real skill; the loose copy is only a deprecation
# notice, and — because it answers to the same skill name — it shadows the plugin
# for pi, which reads SHARED_SKILLS natively.
RETIRED_SKILLS = ("dagster-expert",)


def plugins_for(agent_id):
    """PLUGINS for one agent plus every plugin its ``install_all`` marketplaces
    list. A marketplace with no clone yet contributes nothing (with a warning):
    Claude's projection clones it before it asks, so that only happens to a host
    whose `marketplace add` failed."""
    wanted = [p for p in PLUGINS if agent_id in p.agents]
    seen = {p.qualified for p in wanted}
    for market in MARKETPLACES:
        if not market.install_all or agent_id not in market.agents:
            continue
        listed = market.listed_plugins()
        if listed is None:
            logger.warning("%s: no readable manifest at %s; its plugins are skipped",
                           market.name, market.manifest)
            continue
        wanted += [p for p in listed if p.qualified not in seen]
        seen.update(p.qualified for p in listed)
    return wanted

# MCP servers. `agents` is the single point ADR-0011 promises: one entry reaches
# Claude via `claude mcp add` and pi via its native `~/.pi/agent/mcp.json`.
MCP_SERVERS = (
    McpServer(
        "codegraph", agents=("claude", "pi"),
        command="codegraph", args=["serve", "--mcp"], delegated=True,
        note="code-intelligence graph; `codegraph install` wires Claude itself "
             "(and writes Claude's auto-allow list), so only pi is projected from here",
    ),
    # `memory` (@modelcontextprotocol/server-memory over ~/.agents/memory/memory.jsonl)
    # was declared here until 2026-09-17 and is now in RETIRED_MCP_SERVERS. Its
    # replacement, nmem, is a hosted service behind a per-account bearer token, so it
    # cannot live in the repo at all — scripts/setup.py wires it from ~/.exports.local.
    #
    # The two observability servers are in-cluster Kubernetes services: they resolve
    # only from a devpod, so on any other machine they show as failed to connect.
    McpServer(
        "hp-openobserve", agents=("claude", "pi"),
        url="http://openobserve-mcp.openobserve-standalone.svc.cluster.local/api/default/mcp",
        note="OpenObserve logs/traces; in-cluster only",
    ),
    McpServer(
        "hp-grafana", agents=("claude", "pi"),
        url="http://grafana-mcp.victoria-metrics.svc.cluster.local:8000/mcp",
        note="Grafana / VictoriaMetrics; in-cluster only (the bare :8000 root is a 404)",
    ),
    # The `dagster` plugin's bundled MCP server is Dagster+ (hosted) only. The
    # self-hosted instance gets the community dagster-mcp over its GraphQL API,
    # pinned so a new release is a reviewed change, and read-only (runs, run
    # status, logs, failure summaries; no launch/terminate/reload).
    McpServer(
        "hp-dagster", agents=("claude", "pi"),
        command="uvx", args=["dagster-mcp==0.12.3"],
        env={
            "DAGSTER_URL": "http://dagster-dagster-webserver.dagster.svc.cluster.local",
            "DAGSTER_READ_ONLY": "true",
        },
        note="self-hosted Dagster runs/logs via GraphQL; read-only; in-cluster only",
    ),
)

# Servers this repo used to declare and no longer does. Projection is otherwise
# add-only, which is why this list has to exist: without it a retired server stays
# in the native Pi MCP file forever. `agentmemory` is the case that proved it — retired on
# 2026-08-20 with its unit, env link and npm install, but still declared in
# ~/.agents/mcp.json on 2026-08-28 pointing at a port nothing serves. A name here
# is removed only from files this repo writes, and only when the manifest no longer
# declares it; servers the manifest never knew about are still left alone.
RETIRED_MCP_SERVERS = ("agentmemory", "memory")

# --- pi's extension set ------------------------------------------------------
# pi still leaves sub-agents, memory, plan mode, permission prompts and background
# bash to extensions BY DESIGN (its own README: "Build CLI tools with READMEs, or
# build an extension"). MCP and codemode became built-in in Pi 0.99.0, so the
# adapter that previously supplied MCP is retired. The owner chose full parity
# knowingly (ADR-0012); the *composition* below is mostly forced by peer
# dependencies and tool-name collisions, not preferred.
#
# These are NOT installed by a `pi install` subprocess from this module. They are
# seeded into `packages` in pi's settings.json, and pi installs any missing one
# itself at startup — verified in dist/: resolve() runs with no onMissing callback,
# so installMissing() installs unconditionally (only PI_OFFLINE stops it). That
# removes one subprocess call per package and the partial-install failure mode
# with them.
#
# The `npm:` prefix is MANDATORY. Anything not prefixed
# npm:/git:/github:/http:/https:/ssh: is parsed as a *local path*, and a missing
# local path is skipped SILENTLY — so a bare "pi-lens" yields no extension and no
# warning. pi's own docs/settings.md example gets this wrong.
PI_PACKAGES = (
    PiPackage("npm:pi-subagents",
              note="sub-agents. FORCED choice: pi-claude-marketplace declares a peer on "
                   "`pi-subagents >= 0.35.0`, which only this unscoped package satisfies — "
                   "@tintinweb/ and @gotgenes/ are different package names. All three also "
                   "collide on tool names, so exactly one may be installed. Its `subagents.*` "
                   "keys in pi's settings.json are where omp's modelRoles land"),
    PiPackage("npm:pi-memory",
              note="pi's LOCAL memory layer (markdown+JSON under ~/.pi/agent/memory). "
                   "'Local' means one agent, not one machine — ~/.pi is an env link too. "
                   "There is no shared layer beside it any more — the `memory` MCP server "
                   "was retired on 2026-09-17 (see the module docstring) and its hosted "
                   "replacement, nmem, is wired by scripts/setup.py, not from here. Leave "
                   "its optional qmd index off: it is the package's only egress path"),
    PiPackage("npm:pi-claude-marketplace",
              note="the skills/plugins bridge to Claude. Does NOT read "
                   "~/.claude/plugins/cache — it is an independent marketplace client that "
                   "clones from git itself, so Claude's version-bearing cache paths are "
                   "irrelevant to it. Its declarative config is generated from MARKETPLACES "
                   "+ PLUGINS (see write_pi_claude_plugins)"),
    PiPackage("npm:pi-web-access",
              note="ALL web access, since pi's four built-in tools (read/write/edit/bash) "
                   "include no fetch and no search. Sole owner of `web_search` since "
                   "pi-web-search was retired, plus `source_check`, `get_search_content` "
                   "and — with no substitute anywhere — `fetch_content`, the one keyless "
                   "intranet-capable fetcher (local HTTP, local PDF, local git clone). "
                   "Search is keyless via Exa MCP and dispatches independently of the "
                   "session model, which is the property that survives adding DeepSeek. "
                   "Needs ssrf.allowRanges widened for intranet hosts while "
                   "fetchRouting.allowRemoteHostedProviders stays false. "
                   "Config: web-search.json under PI_CODING_AGENT_DIR, so "
                   "~/.pi/agent/ here — see PI_WEB_SEARCH_PATHS for the fallback "
                   "spelling on a host where that variable is unset"),
    PiPackage("npm:pi-hide-providers",
              note="the provider fence pi does not have. pi has NO provider allowlist — "
                   "verified against the settings schema, models.json (its `models` array "
                   "merges by id and its `apiKey` is the lowest-precedence credential "
                   "source), auth.json's provider-scoped `env` (||-chained, so a blank "
                   "value falls through to process.env) and the extension API "
                   "(unregisterProvider only removes extension-registered providers) — and "
                   "this package's own README documents the same dead ends. It works by "
                   "MONKEY-PATCHING ModelRuntime's getModels/getAvailableSnapshot/"
                   "getAvailable/getModel on session_start, which the author labels as not "
                   "an official SDK mechanism. Accepted with the risk named, as pi-lens "
                   "was. Read PI_HIDE_PROVIDERS_SEED for what it does and does NOT close"),
    PiPackage("npm:pi-lens",
              note="LSP + diagnostics, replacing omp's native LSP, and the nearest thing to "
                   "omp's `edit.mode: hashline` (it ships hashline-anchored edit tools). "
                   "Accepted with a named risk: no CI signal, it pins `pi-tui ^0.84.1` — the "
                   "tightest coupling to pi internals in the set — and it rewrites source "
                   "files. Config: ~/.pi-lens/config.json, OUTSIDE ~/.pi, hence its own env link"),
    PiPackage("npm:@plannotator/pi-extension",
              note="plan mode, which pi also refuses. Set `model: null` in its config or it "
                   "overrides the session model with its bundled claude-sonnet-4-5 default"),
    PiPackage("npm:pi-token-usage-statistics",
              note="per-session token/cost ledger under ~/.pi/agent/token-usage-statistics. "
                   "Read-only over pi's own usage events, no egress and no config file. "
                   "Adopted by hand on the reference host and found in its settings.json "
                   "on 2026-09-03 — the same drift ADR-0011 exists to absorb"),
    # Deliberately NOT here, each for a stated reason:
    # - pi-background-tasks: declared until 2026-09-03 as the background-bash slot.
    #   The owner removed it by hand (settings.json.bak-20260902 still lists it,
    #   the live file does not), so the manifest follows the host rather than
    #   re-seeding a package that was deliberately dropped. Its price was never
    #   small: a provider that rewrites Anthropic request metadata, Fusion routes
    #   gated on subscription OAuth, and the tightest enumerated peer range in the
    #   set (`^0.81‖^0.82‖^0.83‖^0.84`). The background-bash slot is left empty
    #   rather than refilled. Retired via RETIRED_PI_PACKAGES so hosts already
    #   carrying it drop it too.
    # - pi-web-search: declared until 2026-08-28 as "the ONLY candidate reaching
    #   Anthropic's native Messages-API search, so no extra credential". Dropped on
    #   the owner's call once the provider set was pinned to Anthropic now, Codex
    #   and DeepSeek later. Both its tools fail that set: `url_context` is
    #   Gemini-only, so it can never fire, and its `web_search` dispatches on the
    #   *current model's* provider (Gemini/OpenAI/Codex/Anthropic) and hard-errors
    #   rather than falling back — DeepSeek is not in that list. Its one real
    #   advantage, server-side grounded search inside the same inference call, is
    #   also billed per search and lands in Anthropic extra usage under
    #   subscription OAuth, which is the very thing warnings.anthropicExtraUsage is
    #   turned on to surface. Removing it also dissolves the `web_search` name
    #   collision at the root instead of renaming around it.
    # - pi-tinyfish / pi-brave-search: both need a third-party key, both ~3.5 months
    #   stale at 29-60 downloads/week, and both are already providers inside
    #   pi-web-access. The retired set's web-search entry is not restored as-is.
    # - @gotgenes/pi-permission-system: pairs with @gotgenes/pi-subagents, which the
    #   forced sub-agent choice above rules out; and it would be a SECOND approval
    #   broker over the same MCP calls as another adapter ("first synchronous claim
    #   wins") with no documented coordination protocol between them.
)

# --- install channels --------------------------------------------------------
# claude uses its official installer (ADR-0011, "Install channels"): versions
# stay outside git so its self-update keeps working.

# pi's install channel, and it is a constraint rather than a preference (ADR-0012).
# `npm install -g --prefix ~/.local` is the only channel satisfying all three of:
#
#   1. the binary lands at ~/.local/bin/pi, which IS on PATH (~/.path) — the
#      whole point of the switch, since mise's shims reach PATH only through the
#      interactive-zsh `mise activate` integration, so nothing that is not an
#      interactive shell (a VS Code extension host, an editor spawning an ACP
#      server, a just recipe) could ever resolve the mise-installed omp;
#   2. `pi update --self` keeps working: the --prefix breakage of
#      earendil-works/pi#3942 was fixed in 0.72.0, and pi infers the prefix from
#      exactly the <prefix>/lib/node_modules layout that ~/.local produces;
#   3. --ignore-scripts is pi's own documented recommendation and independently
#      avoids the native-postinstall failures of the 2026-08-05 clean-pod run.
#
# Rejected: mise (any backend — reproduces the PATH gap being escaped), npm -g at
# mise's own node prefix (same gap; the pre-omp PiAgent had this defect and nobody
# noticed), the nixpkgs attr (pins the version into the flake, inverting the
# versions-stay-outside-git rule), GitHub-release Bun binaries (pi returns no
# self-update path for the bun-binary method) and pi.dev/install.sh (picks a prefix
# of its own choosing).
#
# NOTE: the `npmCommand` setting must be left UNSET in pi's settings. pi skips
# prefix inference entirely when it is present, silently re-breaking self-update.
PI_NPM_PACKAGE = "@earendil-works/pi-coding-agent"
PI_NPM_PREFIX = HOME / ".local"

# pi's own paths. Its settings file is settings.json (JSON) — config.yml was omp's.
PI_AGENT_DIR = HOME / ".pi" / "agent"
PI_SETTINGS = PI_AGENT_DIR / "settings.json"
PI_CLAUDE_PLUGINS = PI_AGENT_DIR / "claude-plugins.json"

# pi-web-access's own config, in BOTH the places it can live.
# getWebSearchConfigDir() returns PI_CODING_AGENT_DIR when set, else
# $XDG_CONFIG_HOME/pi, else ~/.pi — so `home/.chezmoidata/envlinks.toml` setting
# PI_CODING_AGENT_DIR (for npm's sake; see repair_pi_npm_lockfile) moves this file
# one level down, from ~/.pi/web-search.json to ~/.pi/agent/web-search.json. Both
# are listed because retirement has to reach a host provisioned before that
# variable existed, and because a context the variable does not reach falls back to
# the old spelling. This repo writes nothing here any more and only retires its own
# past key out of it — see RETIRED_PI_WEB_SEARCH.
PI_WEB_SEARCH_PATHS = (
    PI_AGENT_DIR / "web-search.json",
    HOME / ".pi" / "web-search.json",
)

# The npm project pi installs its extensions into. pi creates this file only when
# absent (`existsSync(p) || writeFileSync(…)`) and never rewrites it, npm owns
# `dependencies` inside it, and this repo owns one field: `allowScripts`.
PI_NPM_PROJECT = PI_AGENT_DIR / "npm" / "package.json"

# pi-hide-providers' blocklist. Under PI_AGENT_DIR because the extension resolves it
# with pi's own getAgentDir(), so it follows PI_CODING_AGENT_DIR if that is ever set.
PI_HIDE_PROVIDERS = PI_AGENT_DIR / "hide-providers.json"
PI_NPM_LOCKFILE = PI_AGENT_DIR / "npm" / "package-lock.json"

# pi extension specs this repo used to declare and no longer does. Same reason
# RETIRED_MCP_SERVERS exists: the seed is otherwise add-only, so without this a
# dropped package never leaves. `pi-tinyfish` is the live case — the pre-omp
# settings.json on this host still lists it, and it is abandoned upstream (0.1.1,
# last published 2026-05-15, peer range `*`).
RETIRED_PI_PACKAGES = (
    "npm:pi-mcp-adapter",
    "npm:pi-tinyfish",
    "npm:pi-claude-marketplace@0.13.0",
    "npm:pi-web-search",
    "npm:pi-background-tasks",
)

# The plane-③ preset (ADR-0012). Seeded LEAF BY LEAF and add-only: a key already
# present in pi's settings.json is never overwritten, so `/model`, `/theme` and a
# hand edit all survive. `packages` is the exception and is reconciled instead —
# it is plane ② capability, not preference.
#
# pi's own write path makes this safe: persistScopedSettings re-reads the file
# under a lock and copies in only the fields modified that session, unknown keys
# ride through untouched, and nested objects merge key by key. There is no schema
# and no schemaVersion. A malformed file is never clobbered but IS ignored
# entirely, so this must stay strict JSON.
#
# Three values are NOT carried over from omp's config.yml, having been checked
# against pi 0.84.3's actual schema rather than assumed:
#   - `defaultThinkingLevel: auto` is INVALID here (off|minimal|low|medium|high|
#     xhigh|max), so it becomes `medium`, pi's own default;
#   - `modelRoles` has no upstream equivalent at all — omp's --smol/--slow/--plan
#     and PI_SMOL_MODEL/PI_SLOW_MODEL/PI_PLAN_MODEL are fork additions with zero
#     hits in pi's tarball. The eight roles are remapped onto pi-subagents'
#     `subagents` block below, against ITS vocabulary (oracle/reviewer/worker/…),
#     which is a remap to review rather than a rename;
#   - `theme` is one string, "<light>/<dark>", and `titanium` is not a built-in —
#     it would need ~/.pi/agent/themes/titanium.json first.
#
# `disabledProviders` (~80 ids in omp) has no equivalent, and `enabledModels` is
# NOT a replacement for it — an earlier revision of this comment claimed it "does
# the same job in one glob" and that is wrong twice over.
#
# First, "pi only offers providers with saved credentials" reads as narrower than
# it is: pi counts a provider credentialed when its *environment variable* is set
# (docs/providers.md), and nothing in ~/.pi is involved. On a host that exports
# HF_TOKEN or carries an AWS role, `huggingface` and `amazon-bedrock` are live
# providers pi will happily choose, with no login and no entry in auth.json.
#
# Second, `enabledModels` scopes Ctrl+P cycling and the *initial* model pick
# (main.js buildSessionOptions), and only while it matches something. A pattern
# that matches nothing yields `Warning: No models match pattern …` and an EMPTY
# scope — at which point the model choice falls through to pi's own default and
# the unwanted provider wins anyway. Measured here: with no `anthropic`
# credential, `anthropic/claude-*` matched 0 of 185 available models and the
# session silently landed on amazon-bedrock's us.anthropic.claude-opus-4-6-v1,
# where the pod's IAM role is not authorized to invoke and the run died with
# AccessDeniedException.
#
# So the glob below states the *intent* — only Anthropic's Claude models, with
# `openai-codex` and `deepseek` to be added to it when those providers are
# adopted — and that warning is the honest signal that the chosen provider is not
# authenticated on this host. There is no setting that makes it a hard fence; the
# fix for the warning is `/login` (Claude Pro/Max OAuth) or ANTHROPIC_API_KEY,
# both per-host credential acts this repo deliberately does not project.
#
# Keys with no equivalent anywhere, accepted as lost:
# symbolPreset, autolearn, github, composer, setupVersion, mnemopi.
#
# `npmCommand` is deliberately ABSENT — setting it makes pi skip prefix inference
# and silently breaks `pi update --self` (see PI_NPM_PREFIX).
PI_SETTINGS_SEED = {
    "defaultProvider": "anthropic",
    # Re-pinned from the reference host on 2026-09-03: the main session runs on
    # Fable, sub-agents default to Opus, and only the two judgement roles (oracle,
    # reviewer) are lifted above that. Seeded, so a host that already chose
    # otherwise with /model keeps its choice.
    "defaultModel": "claude-fable-5-1",
    "defaultThinkingLevel": "medium",
    "enabledModels": ["anthropic/claude-*"],
    "modelThinkingLevels": {"anthropic/claude-haiku-4-5": "low"},

    "theme": "light/dark",
    "collapseChangelog": True,
    "autocompleteMaxVisible": 10,
    "showCacheMissNotices": True,

    "compaction": {"enabled": True},
    "retry": {"enabled": True},

    # Telemetry defaults to ON upstream; turn it off explicitly. The Anthropic
    # extra-usage warning stays ON on purpose: with subscription OAuth,
    # third-party-harness tokens can bill as extra usage and this is the only
    # thing that says so.
    "enableInstallTelemetry": False,
    "enableAnalytics": False,
    "enableSkillCommands": True,
    "warnings": {"anthropicExtraUsage": True},
    "defaultProjectTrust": "ask",

    # Read by pi-subagents out of pi's settings.json (pi preserves it as an
    # unknown key). This is where omp's modelRoles land.
    "subagents": {
        "defaultProvider": "anthropic",
        "defaultModel": "anthropic/claude-opus-5",
        "defaultThinking": "medium",
        "maxThinking": "max",
        "agentOverrides": {
            "oracle": {"model": "anthropic/claude-fable-5-1", "thinking": "high"},
            "reviewer": {"model": "anthropic/claude-opus-5", "thinking": "high"},
            "worker": {"model": "anthropic/claude-sonnet-5", "thinking": "medium"},
            "delegate": {"model": "anthropic/claude-sonnet-5", "thinking": "medium"},
            "researcher": {"model": "anthropic/claude-sonnet-5", "thinking": "medium"},
            "scout": {"model": "anthropic/claude-haiku-4-5", "thinking": "low"},
        },
    },
}

# The one thing this repo has ever written into pi-web-access's config, and now
# unwrites. Same reason RETIRED_PI_PACKAGES exists: the seed contract is add-only,
# so without an explicit retirement a value this repo stopped believing in never
# leaves a host it was already projected onto.
#
# The history in one paragraph, because the file is otherwise inexplicable. While
# `npm:pi-web-search` was declared, it and pi-web-access both registered a tool
# named `web_search`, and pi does not warn and continue on that — it FAILS the
# second extension load outright:
#
#   Error: Failed to load extension ".../pi-web-access/index.ts":
#     Tool "web_search" conflicts with ".../pi-web-search/src/index.ts"
#
# taking `fetch_content`, `source_check` and `get_search_content` down with it. pi
# had never started on a host this repo provisioned. pi-web-access was the only one
# of the two with a rename/disable knob, so it yielded the name and its search tool
# was renamed to `web_search_fallback` here.
#
# Retiring pi-web-search dissolves the collision at the root, so the rename is not
# merely unnecessary — it is now actively wrong. pi-web-access owns the only
# `web_search` in the session, and calling it "fallback" misdescribes the sole
# search tool to the model. Removing the key restores the package default.
#
# Only removed when the value still MATCHES what this repo wrote: a name the owner
# chose by hand is theirs, and pi-web-access rewrites this same file itself (the
# curator UI persists `provider`, `/curator` persists the workflow), so it can
# never be owned outright.
RETIRED_PI_WEB_SEARCH = (
    (("toolNames", "webSearch"), "web_search_fallback"),
)

# pi-hide-providers' blocklist, and the plane-③ half of "only the providers I chose"
# (the other half is `enabledModels`, which is an allowlist over MODELS and cannot do
# this job — see its comment above).
#
# A BLOCKLIST, so it has to name what to hide: isHidden() requires an exact
# `rule.provider === provider` match and there is no provider wildcard, so
# "hide everything except anthropic" is not expressible. What is named here is
# therefore the set of providers pi turns on from AMBIENT ENVIRONMENT rather than
# from a login — the ones the owner never chose and cannot un-choose:
#
#   amazon-bedrock  <- AWS_PROFILE | AWS_ACCESS_KEY_ID+SECRET | AWS_BEARER_TOKEN_BEDROCK
#                      | AWS_CONTAINER_CREDENTIALS_* | AWS_WEB_IDENTITY_TOKEN_FILE
#   huggingface     <- HF_TOKEN
#
# Both are set on these hosts for unrelated reasons (the pod's IAM role; the HF
# datasets cache), and neither can be unset for pi alone without also breaking `aws`
# and `hf` inside pi's own bash tool. A rule for a provider that is not present is a
# no-op, so this list is safe on hosts that have neither. Providers the owner DOES
# choose arrive through /login and must never be listed here.
#
# What this closes, measured: the `/model` picker, Ctrl+P cycling and session-restore
# lookups, which read exactly the four ModelRuntime accessors the extension patches.
# That was the whole residual exposure once the chosen provider is authenticated.
#
# What it does NOT close, and the README is wrong about both:
#
#   - `pi --list-models` is NOT filtered. Verified with this exact config in place:
#     all 118 amazon-bedrock models still listed. That path never opens a session, so
#     the session_start patch never runs.
#   - the COLD-START model pick is not filtered either. main.js resolves
#     `enabledModels` and chooses the initial model in buildSessionOptions BEFORE
#     createAgentSession, so before any session_start handler exists. A pattern that
#     matches nothing still falls through to pi's own default, hidden or not. The
#     extension's `model_select` handler is documented in its source as a "safety net"
#     that blocks hidden models, but it only calls ctx.ui.notify() — it does not
#     revert the selection.
#
# So the cold-start fallback is still closed by authenticating the chosen provider
# (which makes `enabledModels` match, so the fallback is never reached), NOT by this
# package. Reconciled rather than add-only seeded, like `packages`: this is policy,
# and `/hide-models add` writes to the same file, so host additions are kept.
PI_HIDE_PROVIDERS_SEED = (
    {"provider": "amazon-bedrock"},
    {"provider": "huggingface"},
)

# pi's own models.json, and the half of the provider fence pi-hide-providers
# cannot do (see PI_HIDE_PROVIDERS_SEED: "the COLD-START model pick is not
# filtered"). Found on the reference host on 2026-09-03 and adopted.
#
# The trick: a provider-level `apiKey` that names an environment variable which
# is never set. pi's own value resolution (docs/models.md, "Missing environment
# variables make the value unresolved") turns that into
# `configuredRequestAuthStatus() -> { configured: false }`, and
# `ModelRuntime.getProviderAuthStatus()` RETURNS that before it ever consults the
# ambient-environment check — so `HF_TOKEN` and the pod's AWS role, which are what
# turn these two providers on in the first place, stop counting as credentials
# for pi while staying available to `hf` and `aws` inside its bash tool. Nothing
# in ~/.pi is touched and no real key is written anywhere.
#
# The variable names are deliberately ones nothing exports (`PI_DISABLE_<ID>`);
# setting one would re-enable the provider with that value as its key, which is
# also the documented escape hatch. Same provider set as the hide rules, for the
# same reason: only the providers pi turns on from ambient environment rather
# than from a login. Reconciled per provider — a `providers.<id>` block already
# on the host (a real custom endpoint, say) is never overwritten, and `models`
# entries are not this repo's to touch.
PI_MODELS = PI_AGENT_DIR / "models.json"
PI_MODELS_SEED = {
    "amazon-bedrock": {"apiKey": "$PI_DISABLE_AMAZON_BEDROCK"},
    "huggingface": {"apiKey": "$PI_DISABLE_HUGGINGFACE"},
}

# The install-script review npm 11.19 demands, decided once here instead of being
# re-asked on every pi startup. pi installs extensions with
# `npm install <specs> --prefix <root> --legacy-peer-deps` — no --ignore-scripts
# and no --allow-scripts — so npm applies its 11.19 default, BLOCKS every
# dependency install script, and ends with the advisory the owner reported:
#
#   npm warn install-scripts Run `npm install-scripts ls` to review, or
#     `npm install-scripts approve <pkg>` to allow.
#
# The advisory is noise, but what it is hiding is not. Three scripts are pending
# and they are not equivalent:
#
#   - node-pty (via @plannotator/webtui ← @plannotator/pi-extension, plan mode):
#     `node scripts/prebuild.js || node-gyp rebuild`. APPROVED, and this one is
#     load-bearing — the 1.1.0 tarball ships prebuilds for darwin and win32
#     ONLY, so on Linux the binary exists only if that script runs. This host has
#     build/Release/pty.node from a provisioning run under an older npm default;
#     a clean host under 11.19 would silently get plan mode's web TUI with no
#     native module at all. Blocking it is the actual bug here, not the warning.
#   - @ast-grep/cli (← pi-lens): a postinstall that wires up the launcher for the
#     platform package. APPROVED. Lower stakes than node-pty — the real binary
#     ships in @ast-grep/cli-linux-x64-gnu either way — but there is no reason to
#     leave a reviewed native-toolchain package half-installed.
#   - pi-memory: a postinstall gated on `isDevCheckout()`, which is false by
#     construction under node_modules. DENIED, not approved: a name-only `false`
#     entry is the permanent record that this one was read and is a no-op, and it
#     survives a later `npm install-scripts approve --all`.
#
# Written into `allowScripts` in PI_NPM_PROJECT, npm's own documented home for
# this decision, and seeded BEFORE pi's first startup precisely so the node-pty
# build is allowed on the install that first creates the tree. Entries are
# name-only rather than pinned (`pkg@1.2.3`): pi's lockfile entries carry no
# `resolved` URL, so npm cannot pin them, and a pin would in any case expire on
# the next extension bump and re-raise the warning on every host.
PI_NPM_PROJECT_SEED = {
    "name": "pi-extensions",
    "private": True,
    "allowScripts": {
        "node-pty": True,
        "@ast-grep/cli": True,
        "pi-memory": False,
    },
}

# Agent ids that `codegraph install --target` accepts (a bad id makes it print the
# list). pi is not one of them — it gets codegraph through its native MCP file.
CODEGRAPH_TARGETS = ("claude",)


# --- small filesystem / mise helpers ----------------------------------------


def _read(path):
    try:
        return path.read_text()
    except OSError:
        return ""


def _stdout(completed):
    """Decoded, stripped stdout of a ``run_command(capture_output=True)`` result."""
    out = getattr(completed, "stdout", b"") or b""
    if isinstance(out, bytes):
        out = out.decode("utf-8", "replace")
    return out.strip()


def _mise_which(ctx, name):
    """Resolve a mise-managed binary (``mise which <name>``), or None.

    mise's shims only land on PATH through the *shell* integration, never in this
    process. `mise which` resolves the installed binary even when its dir is off
    this process' PATH, and is a cheap non-zero exit for tools mise does not
    manage.

    Only ``_npm`` needs this now. No agent binary does any more, and that is the
    point of ADR-0012's install channel: a third-slot binary reachable only
    through `mise which` is a binary no IDE or ACP client can launch either.
    """
    mise = shutil.which("mise")
    if not mise:
        return None
    out = ctx.run_command([mise, "which", name], capture_output=True, check=False,
                          probe=True)
    resolved = _stdout(out)
    if resolved and pathlib.Path(resolved).is_file():
        return resolved
    return None


def _nvm_bin(name):
    """``$NVM_DIR/versions/node/<newest>/bin/<name>`` or None. Node is nvm's
    (home/.chezmoidata/node.toml, scripts/node.py) and nvm.sh only reaches an
    interactive zsh, so resolve the newest installed Node here the way ~/.path
    does for non-interactive shells."""
    versions = pathlib.Path(os.environ.get("NVM_DIR") or HOME / ".nvm") / "versions" / "node"
    if not versions.is_dir():
        return None

    def key(p):
        return tuple(int(x) for x in p.name.lstrip("v").split(".") if x.isdigit())
    for ver in sorted(versions.iterdir(), key=key, reverse=True):
        cand = ver / "bin" / name
        if cand.exists():
            return str(cand)
    return None


_NPM = []  # one-slot cache: `mise which npm` is a mise start-up per call


def _npm(ctx):
    """Path to the npm of the mise-managed node runtime, or None.

    ``shutil.which`` is not enough. ``setup_runtimes`` materializes node under
    ``~/.local/share/mise/installs/…``, which reaches PATH only through mise's
    *shell* integration — never in this process. On a machine whose shell has mise
    activated the plain lookup happens to work; on a fresh one it always misses,
    which once silently skipped the npm-installed agents entirely (found on a clean
    devpod bootstrap, 2026-08-05). So ask mise where npm is.
    """
    if _NPM:
        return _NPM[0]
    npm = shutil.which("npm") or _nvm_bin("npm") or _mise_which(ctx, "npm")
    if not npm:
        if ctx.dry_run:
            # Describe-only run: nothing is installed, so name the command anyway.
            npm = "npm"
        else:
            logger.warning("npm not resolvable via PATH or `mise which npm`; skipping pi")
    _NPM.append(npm)
    return npm


def _npx(ctx):
    """Path to the npx of the mise-managed node runtime, or None. Same PATH gap
    and same resolution order as ``_npm`` — see its docstring."""
    npx = shutil.which("npx") or _nvm_bin("npx") or _mise_which(ctx, "npx")
    if not npx:
        if ctx.dry_run:
            return "npx"
        logger.warning("npx not resolvable via PATH or `mise which npx`; "
                       "skipping the skills-CLI projection")
    return npx


def ensure_node_on_path(ctx):
    """Put the mise node's bin dir on this process' PATH.

    Resolving npm by absolute path is not enough, because the *children* need node
    too: npm runs a dependency's ``postinstall`` as ``sh -c node …``, and pi itself
    is a node script behind a ``#!/usr/bin/env node`` shebang. On a clean pod that
    failed with ``node: not found`` until this existed.

    Same idea as ``Ctx._extend_path`` for ~/.local/bin: this process installs a
    tool and then uses it, so it needs the PATH the login shell would have.
    """
    npm = _npm(ctx)
    if not npm or npm == "npm":
        return
    bin_dir = str(pathlib.Path(npm).parent)
    path = os.environ.get("PATH", "").split(os.pathsep)
    if bin_dir not in path:
        os.environ["PATH"] = os.pathsep.join([bin_dir, *path])
        logger.info("added the mise node bin dir to PATH: %s", bin_dir)


def _link(ctx, link, target, absorb=False):
    """Point ``link`` at ``target``, non-destructively.

    A correct link is a no-op; a link pointing elsewhere is repointed; a *real*
    file or directory is moved to ``<name>.backup`` first — the same suffix Home
    Manager uses, so a bootstrap only ever has one backup convention (ADR-0009).
    The plan describes that move in its own highlighted section (ADR-0010).

    ``absorb`` handles the one case where a *.backup would lose real content: a
    tool that reads the linked file, appends to it, and writes the result back
    over the link path — which replaces the symlink with a regular file. A
    delegated installer does exactly this to an agent's instruction file (on a
    clean pod codegraph left the shared source plus 803 bytes of its own). When
    the displaced file starts with the target's content, the addition is folded
    into the target — the single source keeps it — and the link is restored.
    """
    if ctx.dry_run:
        logger.info("[DRY-RUN] would link %s -> %s", link, target)
        return
    if link.is_symlink():
        if os.readlink(str(link)) == str(target):
            return
        link.unlink()
    elif link.exists():
        if absorb and _absorb_into_target(link, target):
            link.symlink_to(target)
            return
        backup = link.with_name(link.name + ".backup")
        logger.warning("%s exists and is not a link; moving it to %s", link, backup)
        if backup.is_dir() and not backup.is_symlink():
            shutil.rmtree(str(backup))
        elif backup.exists() or backup.is_symlink():
            backup.unlink()
        shutil.move(str(link), str(backup))
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(target)
    logger.info("linked %s -> %s", link, target)


def _absorb_into_target(link, target):
    """Fold an appended-to copy back into ``target``. True when it was handled.

    Only the unambiguous shape is accepted — the displaced file is the target's
    content plus a suffix — because anything else is a genuine conflict that
    deserves the .backup and a warning rather than a guess.
    """
    if not (link.is_file() and target.is_file()):
        return False
    try:
        displaced, existing = link.read_text(), target.read_text()
    except (OSError, UnicodeDecodeError):
        return False
    if displaced == existing:
        link.unlink()
        return True
    if not displaced.startswith(existing):
        return False
    target.write_text(displaced)
    link.unlink()
    logger.info("absorbed %d bytes appended to %s back into %s",
                len(displaced) - len(existing), link, target)
    return True


def _shared_mcp_is_usable():
    """True when the shared MCP file is absent or mergeable."""
    if not SHARED_MCP.exists():
        return True
    try:
        return isinstance(json.loads(SHARED_MCP.read_text()), dict)
    except ValueError:
        return False


def _link_is_current(link, target):
    """Read-only sibling of ``_link``, for the plan."""
    try:
        return link.is_symlink() and os.readlink(str(link)) == str(target)
    except OSError:
        return False


def ensure_shared_root(ctx):
    """Create ``~/.agents`` + ``~/.agents/skills`` and seed the instruction
    source if it is missing. Seeding only: an existing AGENTS.md is the owner's
    text and is never rewritten."""
    if ctx.dry_run:
        logger.info("[DRY-RUN] would ensure %s, %s and seed %s",
                    AGENTS_DIR, SHARED_SKILLS, SHARED_INSTRUCTIONS)
        return
    SHARED_SKILLS.mkdir(parents=True, exist_ok=True)
    if not SHARED_INSTRUCTIONS.exists():
        SHARED_INSTRUCTIONS.write_text(SHARED_INSTRUCTIONS_SEED)
        logger.info("seeded the shared instruction source -> %s", SHARED_INSTRUCTIONS)


def write_shared_mcp(ctx):
    """Project every ``pi``-targeting MCP server into the shared MCP file.

    The merge is still add-only: declared servers are updated, anything else the
    owner put here is kept, and an unparseable file is moved aside (``.backup``)
    rather than discarded.

    Pi's native MCP path is then symlinked to that shared file, so Pi sees the
    same schema and server set as the CLI projections.
    """
    wanted = {s.name: s.block() for s in MCP_SERVERS if "pi" in s.agents}
    if ctx.dry_run:
        logger.info("[DRY-RUN] would declare %s in %s and link %s -> %s",
                    ", ".join(wanted) or "nothing", SHARED_MCP, PI_MCP, SHARED_MCP)
        return
    data = {}
    # Preserve a native file created by Pi before the shared link existed.
    if not SHARED_MCP.exists() and PI_MCP.exists() and not PI_MCP.is_symlink():
        try:
            data = json.loads(PI_MCP.read_text())
        except ValueError:
            data = {}
        backup = PI_MCP.with_name(PI_MCP.name + ".backup")
        shutil.move(str(PI_MCP), str(backup))
        logger.info("migrated native Pi MCP file to %s", SHARED_MCP)
    elif SHARED_MCP.exists():
        try:
            data = json.loads(SHARED_MCP.read_text())
        except ValueError:
            data = None
        if not isinstance(data, dict):
            backup = SHARED_MCP.with_name(SHARED_MCP.name + ".backup")
            logger.warning("%s is not a JSON object; moving it to %s", SHARED_MCP, backup)
            shutil.move(str(SHARED_MCP), str(backup))
            data = {}
    servers = data.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
    # Reconcile, not merely add: a server this repo used to declare and no longer
    # does must be able to leave. `agentmemory` is the live case — retired on
    # 2026-08-20 but still sitting in this file on 2026-08-28, pointing at a port
    # nothing serves, because projection had only ever been add-only. Anything the
    # manifest never declared is still left alone.
    for stale in [n for n in servers if n in RETIRED_MCP_SERVERS and n not in wanted]:
        logger.info("removing retired MCP server %r from %s", stale, SHARED_MCP)
        servers.pop(stale)
    servers.update(wanted)
    data["mcpServers"] = servers
    SHARED_MCP.parent.mkdir(parents=True, exist_ok=True)
    SHARED_MCP.write_text(json.dumps(data, indent=2) + "\n")
    _link(ctx, PI_MCP, SHARED_MCP)
    logger.info("declared %s in %s; Pi path linked to shared source", ", ".join(sorted(wanted)), SHARED_MCP)


def _seed_missing_leaves(current, seed):
    """Add every leaf of ``seed`` that ``current`` does not already have.

    Recurses into dicts so nested objects merge per *leaf*: seeding one
    ``subagents.agentOverrides`` entry cannot wipe the others, and a value the host
    changed is never overwritten. Returns True when anything was added.
    """
    changed = False
    for key, value in seed.items():
        if isinstance(value, dict):
            existing = current.get(key)
            if not isinstance(existing, dict):
                if key in current:
                    # The host replaced this object with a scalar. Their call.
                    continue
                current[key] = {}
                existing = current[key]
            if _seed_missing_leaves(existing, value):
                changed = True
        elif key not in current:
            current[key] = value
            changed = True
    return changed


def seed_pi_settings(ctx):
    """Seed ``~/.pi/agent/settings.json`` — plane ③ preset, plane ② packages.

    Two contracts in one file, split by ADR-0011's planes (ADR-0012):

    * ``packages`` is **capability**, so it is reconciled: every manifest spec is
      ensured present and every *retired* spec is removed. Host additions are
      kept. A uniform add-only rule was tried and falsified — the pre-omp
      settings.json on this host already had a ``packages`` key, so add-only would
      have declined to write the new list and left pi running the old four
      including the abandoned ``pi-tinyfish``.
    * everything else is **preference**, seeded leaf by leaf and never overwritten,
      so ``/model``, ``/theme`` and hand edits survive re-projection.

    pi acts on ``packages`` itself: at startup it resolves the array with no
    onMissing callback and installs anything missing, so this replaces a
    one-``pi install``-per-package projection and the partial-install failure mode
    that came with it.
    """
    wanted = [pkg.spec for pkg in PI_PACKAGES]
    if ctx.dry_run:
        logger.info("[DRY-RUN] would seed %s (%d preference key(s)) and reconcile "
                    "%d package(s); pi installs them itself at startup",
                    PI_SETTINGS, len(PI_SETTINGS_SEED), len(wanted))
        return
    current = {}
    if PI_SETTINGS.exists():
        try:
            current = json.loads(PI_SETTINGS.read_text())
        except ValueError:
            current = None
        if not isinstance(current, dict):
            backup = PI_SETTINGS.with_name(PI_SETTINGS.name + ".backup")
            logger.warning("%s is not a JSON object; moving it to %s", PI_SETTINGS, backup)
            shutil.move(str(PI_SETTINGS), str(backup))
            current = {}

    changed = _seed_missing_leaves(current, PI_SETTINGS_SEED)

    packages = current.get("packages")
    if not isinstance(packages, list):
        packages = []
    kept = [s for s in packages
            if isinstance(s, str) and s not in RETIRED_PI_PACKAGES and s not in wanted]
    dropped = [s for s in packages if isinstance(s, str) and s in RETIRED_PI_PACKAGES]
    # Object-form entries ({"source": …, …}) are the host's own filtering; leave them.
    objects = [s for s in packages if not isinstance(s, str)]
    reconciled = wanted + kept + objects
    if reconciled != packages:
        current["packages"] = reconciled
        changed = True
    for spec in dropped:
        logger.info("removing retired pi package %r from %s", spec, PI_SETTINGS)

    if not changed:
        logger.info("%s already carries the preset and every package", PI_SETTINGS)
        return
    PI_SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    PI_SETTINGS.write_text(json.dumps(current, indent=2) + "\n")
    logger.info("seeded %s: %d package(s) declared, %d preference key(s) present",
                PI_SETTINGS, len(reconciled), len(PI_SETTINGS_SEED))


def _pi_web_search_retired_paths():
    """The PI_WEB_SEARCH_PATHS entries that still carry a retired key. Read-only, for
    the plan; ADR-0010 wants the plan to list only steps that will actually do
    something.
    """
    hits = []
    for config_path in PI_WEB_SEARCH_PATHS:
        try:
            current = json.loads(config_path.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(current, dict):
            continue
        for path, retired_value in RETIRED_PI_WEB_SEARCH:
            node = current
            for key in path[:-1]:
                if not isinstance(node, dict):
                    break
                node = node.get(key)
            if isinstance(node, dict) and node.get(path[-1]) == retired_value:
                hits.append(config_path)
                break
    return hits


def _reconcile_one_web_search(ctx, config_path):
    """Drop retired keys from one pi-web-access config file."""
    if not config_path.exists():
        return
    try:
        current = json.loads(config_path.read_text())
    except ValueError:
        current = None
    if not isinstance(current, dict):
        # Not ours to interpret, and pi-web-access will complain about it loudly
        # enough on its own. seed_pi_settings moves such a file aside because it
        # has something to write; here there is nothing left to write.
        logger.warning("%s is not a JSON object; leaving it alone", config_path)
        return

    removed = []
    for path, retired_value in RETIRED_PI_WEB_SEARCH:
        parents, node = [], current
        for key in path[:-1]:
            if not isinstance(node, dict) or key not in node:
                node = None
                break
            parents.append((node, key))
            node = node[key]
        if not isinstance(node, dict) or node.get(path[-1]) != retired_value:
            continue
        del node[path[-1]]
        removed.append("/".join(path))
        # Prune objects this repo created and just emptied, innermost first.
        for parent, key in reversed(parents):
            if parent[key] == {}:
                del parent[key]

    if not removed:
        return
    if ctx.dry_run:
        logger.info("[DRY-RUN] would drop retired key(s) %s from %s%s",
                    ", ".join(removed), config_path,
                    " and delete the now-empty file" if not current else "")
        return
    for key in removed:
        logger.info("removing retired key %r from %s", key, config_path)
    if not current:
        config_path.unlink()
        logger.info("%s is empty after retirement; removed it", config_path)
        return
    config_path.write_text(json.dumps(current, indent=2) + "\n")
    config_path.chmod(0o600)


def reconcile_pi_web_search(ctx):
    """Drop retired keys from pi-web-access's store, in both places it can live.

    The mirror image of ``seed_pi_settings``' retirement half, for the one key this
    repo used to write there. See RETIRED_PI_WEB_SEARCH for what and why, and
    PI_WEB_SEARCH_PATHS for why there are two paths rather than one.

    A file is deleted outright if retirement empties it, since in that case it
    exists only because this repo wrote it; a file holding anything else — a search
    provider key, a curator preference — is left in place with the rest intact.
    """
    for config_path in PI_WEB_SEARCH_PATHS:
        _reconcile_one_web_search(ctx, config_path)


def _hide_rule_key(rule):
    """``(provider, model)`` identity of a hide rule, with the two spellings of "the
    whole provider" — no ``model`` key and ``model: "*"`` — collapsed, since
    ``isHidden`` treats them identically.
    """
    if not isinstance(rule, dict):
        return None
    provider = rule.get("provider")
    if not isinstance(provider, str):
        return None
    model = rule.get("model")
    return (provider, None if model in (None, "*") else model)


def seed_pi_hide_providers(ctx):
    """Reconcile the hide rules in ``~/.pi/agent/hide-providers.json``.

    Reconciled, not add-only merged: every rule in PI_HIDE_PROVIDERS_SEED is ensured
    present because it is policy, while rules the host added — by hand or through
    ``/hide-models add``, which writes this same file — are kept untouched. Nothing
    is ever removed; unlike ``packages`` there is no retirement set here, because a
    stale hide rule costs nothing (a rule for an absent provider is a no-op).
    """
    if ctx.dry_run:
        logger.info("[DRY-RUN] would ensure %d hide rule(s) in %s",
                    len(PI_HIDE_PROVIDERS_SEED), PI_HIDE_PROVIDERS)
        return
    current = {}
    if PI_HIDE_PROVIDERS.exists():
        try:
            current = json.loads(PI_HIDE_PROVIDERS.read_text())
        except ValueError:
            current = None
        if not isinstance(current, dict):
            backup = PI_HIDE_PROVIDERS.with_name(PI_HIDE_PROVIDERS.name + ".backup")
            logger.warning("%s is not a JSON object; moving it to %s",
                           PI_HIDE_PROVIDERS, backup)
            shutil.move(str(PI_HIDE_PROVIDERS), str(backup))
            current = {}

    rules = current.get("hide")
    if not isinstance(rules, list):
        rules = []
    have = {_hide_rule_key(r) for r in rules}
    missing = [dict(r) for r in PI_HIDE_PROVIDERS_SEED if _hide_rule_key(r) not in have]
    if not missing:
        logger.info("%s already hides every provider the manifest names",
                    PI_HIDE_PROVIDERS)
        return
    current["hide"] = rules + missing
    PI_HIDE_PROVIDERS.parent.mkdir(parents=True, exist_ok=True)
    PI_HIDE_PROVIDERS.write_text(json.dumps(current, indent=2) + "\n")
    logger.info("added %d hide rule(s) to %s: %s", len(missing), PI_HIDE_PROVIDERS,
                ", ".join(r["provider"] for r in missing))


def seed_pi_models(ctx):
    """Seed the provider blocks in ``~/.pi/agent/models.json`` (PI_MODELS_SEED).

    Add-only per provider: a ``providers.<id>`` object the host already has is
    theirs, whatever it says, and every other key in the file (``models``, a
    provider the manifest never named) rides through untouched. Like
    ``hide-providers.json``, nothing is ever removed — an unset-variable
    ``apiKey`` on a provider that is not present costs nothing.
    """
    if ctx.dry_run:
        logger.info("[DRY-RUN] would ensure %d provider fence(s) in %s",
                    len(PI_MODELS_SEED), PI_MODELS)
        return
    current = {}
    if PI_MODELS.exists():
        try:
            current = json.loads(PI_MODELS.read_text())
        except ValueError:
            current = None
        if not isinstance(current, dict):
            backup = PI_MODELS.with_name(PI_MODELS.name + ".backup")
            logger.warning("%s is not a JSON object; moving it to %s", PI_MODELS, backup)
            shutil.move(str(PI_MODELS), str(backup))
            current = {}

    providers = current.get("providers")
    if not isinstance(providers, dict):
        if "providers" in current:
            # The host replaced the object with something else. Their call.
            logger.warning("%s: `providers` is not an object; leaving it alone", PI_MODELS)
            return
        providers = {}
    missing = {pid: dict(block) for pid, block in PI_MODELS_SEED.items()
               if pid not in providers}
    if not missing:
        logger.info("%s already fences every provider the manifest names", PI_MODELS)
        return
    providers.update(missing)
    current["providers"] = providers
    PI_MODELS.parent.mkdir(parents=True, exist_ok=True)
    PI_MODELS.write_text(json.dumps(current, indent=2) + "\n")
    logger.info("fenced %d provider(s) in %s: %s", len(missing), PI_MODELS,
                ", ".join(sorted(missing)))


def _pi_npm_lockfile_escaped_count():
    """How many ``package-lock.json`` entries have escaped the npm root, for the
    plan. 0 when the file is absent, unreadable or healthy.
    """
    try:
        lock = json.loads(PI_NPM_LOCKFILE.read_text())
    except (OSError, ValueError):
        return 0
    packages = lock.get("packages") if isinstance(lock, dict) else None
    if not isinstance(packages, dict):
        return 0
    return sum(1 for k in packages if isinstance(k, str) and k.startswith("../"))


def repair_pi_npm_lockfile(ctx):
    """Delete ``~/.pi/agent/npm/package-lock.json`` when it has escaped the npm root.

    ADR-0009 makes ``~/.pi`` a Tier-B out-of-store symlink to stateRoot. pi derives
    its extension root as ``<agentDir>/npm`` from ``~/.pi/agent`` and hands that
    **symlinked** path to ``npm install --prefix``, from whatever directory the
    session happens to be in. npm then resolves ``node_modules`` through the
    symlink to its real location but keeps the symlinked prefix, so it records
    every package as a path *escaping* the prefix::

        ../../../../<stateRoot>/.pi/agent/npm/node_modules/<pkg>

    On the next install those relative keys are re-resolved against the *real*
    root, so each one gains another copy of the stateRoot segment and is written
    back alongside — not instead of — the correct entry. Measured on this host with
    ``npm install --prefix ~/.pi/agent/npm`` repeated from a foreign cwd:

        install 1 -> 330 entries, 329 escaping, no warning
        install 2 -> 641 entries, 640 escaping, npm's install-scripts advisory appears
        install 3 -> 952 entries, 951 escaping, and so on, +311 every time

    The host that prompted this had reached 3082 entries in a 1.9 MB lockfile, only
    330 of them real, with 13 stacked stateRoot segments. That is what was actually
    emitting the reported ``npm warn install-scripts`` line: npm cannot read a
    package.json for a phantom entry, so it reports the package as unreviewed no
    matter what ``allowScripts`` says — and the same phantom entries inflated
    ``npm audit`` from 302 packages to 2433. Repairing it is not cosmetic.

    Deleting the file is the whole repair: npm rebuilds it from the installed tree
    on the next install, and a lockfile is not load-bearing here — this tree is a
    cache of extension installs, not a reproducible build. Verified: with a clean
    lockfile the same repeated install stays at 330 entries and 0 escaping keys
    when the prefix is the realpath, and re-corrupts only through the symlinked
    prefix, so this runs on every projection rather than once.

    The cause is upstream of this repo: it is pi's ``--prefix <symlink>`` call, not
    the seed. Fixing it at the source would mean pointing pi at the realpath with
    ``PI_CODING_AGENT_DIR=<stateRoot>/.pi/agent`` in ``home.sessionVariables`` —
    correct, but it also relocates pi-web-access's ``web-search.json`` (it reads
    the same variable) and needs a chezmoi apply, so it is a separate change.
    """
    try:
        lock = json.loads(PI_NPM_LOCKFILE.read_text())
    except (OSError, ValueError):
        return
    packages = lock.get("packages") if isinstance(lock, dict) else None
    if not isinstance(packages, dict):
        return
    escaped = [k for k in packages if isinstance(k, str) and k.startswith("../")]
    if not escaped:
        return
    if ctx.dry_run:
        logger.info("[DRY-RUN] would delete %s: %d of %d entries have escaped the npm "
                    "root; npm rebuilds it on the next install", PI_NPM_LOCKFILE,
                    len(escaped), len(packages))
        return
    PI_NPM_LOCKFILE.unlink()
    logger.info("deleted %s: %d of %d entries had escaped the npm root through the "
                "~/.pi symlink; npm rebuilds it on the next install", PI_NPM_LOCKFILE,
                len(escaped), len(packages))


def seed_pi_npm_project(ctx):
    """Seed ``allowScripts`` into ``~/.pi/agent/npm/package.json``.

    Same add-only seed contract as the two files above, and safe for the same
    reason: pi writes this file only when it is absent and npm maintains
    ``dependencies`` in place, so a leaf-by-leaf merge cannot collide with either.

    Ordering matters. This runs during projection, before the owner first starts
    pi, which is what lets the very first extension install run node-pty's build
    script — see PI_NPM_PROJECT_SEED for why that one is not optional on Linux.
    """
    if ctx.dry_run:
        logger.info("[DRY-RUN] would seed %s with %d reviewed install-script "
                    "decision(s)", PI_NPM_PROJECT,
                    len(PI_NPM_PROJECT_SEED["allowScripts"]))
        return
    current = {}
    if PI_NPM_PROJECT.exists():
        try:
            current = json.loads(PI_NPM_PROJECT.read_text())
        except ValueError:
            current = None
        if not isinstance(current, dict):
            backup = PI_NPM_PROJECT.with_name(PI_NPM_PROJECT.name + ".backup")
            logger.warning("%s is not a JSON object; moving it to %s", PI_NPM_PROJECT, backup)
            shutil.move(str(PI_NPM_PROJECT), str(backup))
            current = {}

    if not _seed_missing_leaves(current, PI_NPM_PROJECT_SEED):
        logger.info("%s already carries every install-script decision", PI_NPM_PROJECT)
        return
    PI_NPM_PROJECT.parent.mkdir(parents=True, exist_ok=True)
    PI_NPM_PROJECT.write_text(json.dumps(current, indent=2) + "\n")
    logger.info("seeded %s: %d install-script decision(s), so npm stops asking on "
                "every pi startup", PI_NPM_PROJECT,
                len(PI_NPM_PROJECT_SEED["allowScripts"]))


def write_pi_claude_plugins(ctx):
    """Generate ``~/.pi/agent/claude-plugins.json`` from MARKETPLACES + PLUGINS.

    ``pi-claude-marketplace`` documents this file in its own source as "the
    USER-AUTHORED desired state", against a deliberately lenient schema
    (``additionalProperties: true`` at every level, every key optional). Its
    plugin key is ``<plugin>@<marketplace>`` — the same string ``Plugin.qualified``
    already produces and the same shape Claude's own ``enabledPlugins`` uses — so
    these two tables are isomorphic to this file and it is generated rather than
    hand-kept. This is what makes marketplaces and plugins a genuinely three-way
    single point instead of a two-way one.

    **Ownership split.** The repo owns this base file; the machine owns
    ``claude-plugins.local.json``, whose entries *replace* same-keyed base entries
    wholesale. The extension patches the base only on explicit mutating commands,
    at entry level, and carries its own architectural guard against serializing a
    merged view back over the base — so re-projecting here cannot stomp a
    deliberate per-machine deviation, and the extension cannot absorb the override
    layer. That is why this file is reconciled rather than add-only merged.

    Plugin versions are deliberately absent: they are a machine fact in the
    extension's own ``state.json``. Marketplace pinning would be a git ref inside
    ``source``; the bare ``owner/repo`` entries here float the default branch, the
    same trade Claude's projection already makes.
    """
    data = {
        "schemaVersion": 1,
        "marketplaces": {
            m.name: {"source": m.source, "autoupdate": True}
            for m in MARKETPLACES if "pi" in m.agents
        },
        "plugins": {
            p.qualified: {"enabled": True}
            for p in plugins_for("pi")
        },
    }
    if ctx.dry_run:
        logger.info("[DRY-RUN] would write %s (%d marketplace(s), %d plugin(s))",
                    PI_CLAUDE_PLUGINS, len(data["marketplaces"]), len(data["plugins"]))
        return
    PI_CLAUDE_PLUGINS.parent.mkdir(parents=True, exist_ok=True)
    PI_CLAUDE_PLUGINS.write_text(json.dumps(data, indent=2) + "\n")
    logger.info("declared %d marketplace(s) + %d plugin(s) in %s",
                len(data["marketplaces"]), len(data["plugins"]), PI_CLAUDE_PLUGINS)


# --- the agents --------------------------------------------------------------


class Agent:
    """One coding agent: how to install its CLI, and how to project the manifest
    onto it with that CLI. Self-registers by ``id`` so ``--agents=<spec>`` can
    name it."""

    _registry = {}

    id = ""
    binary = ""
    description = ""
    # $HOME-relative config dir, for the plan's wording only — this module never
    # writes an agent's own config file.
    config_dir = ""

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if cls.id:
            Agent._registry[cls.id] = cls

    @classmethod
    def names(cls):
        return list(cls._registry.keys())

    @classmethod
    def get(cls, agent_id):
        return cls._registry[agent_id]()

    @classmethod
    def resolve(cls, raw):
        """Resolve a comma-separated ``--agents`` spec to an ordered, de-duplicated
        id list. Accepts ids, ``all`` (every agent, the default) and ``none``
        (provision no agent at all) — the same spec shape ``--system`` uses."""
        requested = set()
        for part in raw.split(","):
            part = part.strip().lower()
            if not part or part == "none":
                continue
            if part in ("all", "default"):
                requested.update(cls._registry.keys())
            elif part in cls._registry:
                requested.add(part)
            else:
                logger.warning("Unknown agent: %s (have: %s, all, none)",
                               part, ", ".join(cls.names()))
        return [name for name in cls._registry if name in requested]

    # -- install ------------------------------------------------------------
    def cli(self, ctx):
        found = shutil.which(self.binary)
        if found:
            return found
        # Under --dry-run nothing was actually installed, so fall back to the bare
        # name: a describe run must still print the projection commands rather
        # than silently dropping the whole step.
        return self.binary if ctx.dry_run else None

    def install(self, ctx):
        raise NotImplementedError

    # -- projection ---------------------------------------------------------
    def project(self, ctx):
        raise NotImplementedError

    def plan(self, ctx, add):
        raise NotImplementedError

    def relink(self, ctx):
        """Re-assert links that a *delegated* installer may have replaced.

        Called after codegraph, which writes into the agents' instruction files;
        an installer that appends and writes back turns a symlink into a regular
        file, so the link has to be re-established once the delegates are done.
        No-op for agents nothing else writes to."""

    # -- shared projection helpers ------------------------------------------
    def _marketplaces(self):
        return [m for m in MARKETPLACES if self.id in m.agents]

    def _plugins(self):
        return plugins_for(self.id)

    def _mcp_servers(self):
        """Manifest MCP servers this agent wants *and* that we project ourselves
        (a delegated one is written by its own installer)."""
        return [s for s in MCP_SERVERS if self.id in s.agents and not s.delegated]


class ClaudeAgent(Agent):
    id = "claude"
    binary = "claude"
    description = "Claude Code"
    config_dir = "~/.claude"

    # The thin instruction shell (ADR-0011 plane ①). Claude only discovers
    # AGENTS.md when CLAUDE.md does not exist, so this shell imports the shared
    # source and holds Claude-only lines — and nothing else.
    SHELL = HOME / ".claude" / "CLAUDE.md"
    IMPORT_LINE = "@~/.agents/AGENTS.md"
    SHELL_SEED = """\
{import_line}

# Claude-only

<!-- Claude-specific rules ONLY. Anything another agent would also want belongs
     in ~/.agents/AGENTS.md — see ADR-0011 plane ①. -->
"""
    SETTINGS = HOME / ".claude" / "settings.json"
    # The single point is protected by discipline alone (ADR-0011, Consequences),
    # so do the cheap check the ADR asks for instead of trusting it: warn when the
    # shell grows past a plausible size for "an import plus a few Claude-only
    # lines".
    SHELL_MAX_LINES = 40
    LEGACY_PLUGIN_ALIASES = (
        "dev_loop@agent-skillset",
        "fetch_external_knowledge@agent-skillset",
    )

    def install(self, ctx):
        if shutil.which(self.binary):
            logger.info("claude CLI already installed")
            return
        logger.info("installing Claude Code CLI")
        # check=False: a vendor installer that fails must not abort the rest of
        # the setup phase (the old curl|bash call was non-fatal too).
        ctx.package_manager("scripts").install(
            ctx, Script("https://claude.ai/install.sh", interpreter="bash", check=False)
        )

    def project(self, ctx):
        self._instruction_shell(ctx)
        self._seed_settings(ctx)
        claude = self.cli(ctx)
        if not claude:
            if not ctx.dry_run:
                logger.warning("claude CLI not resolvable; skipping its projection")
            return
        # agent-skillset renamed these bundles from snake_case to kebab-case.
        # Claude keeps old enabledPlugins keys additively, so remove only these
        # known aliases before installing the canonical IDs; otherwise the same
        # skills/hooks are loaded twice.
        try:
            enabled = json.loads(self.SETTINGS.read_text()).get("enabledPlugins", {})
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            enabled = {}
        for plugin in self.LEGACY_PLUGIN_ALIASES:
            if plugin not in enabled:
                continue
            ctx.run_command([claude, "plugin", "uninstall", plugin, "--scope", "user"],
                            check=False, stdin_devnull=True)
        for market in self._marketplaces():
            ctx.run_command([claude, "plugin", "marketplace", "add", market.source],
                            check=False, stdin_devnull=True)
            if market.install_all:
                # `add` is a no-op for a known marketplace: refresh the clone so
                # the list read next is today's.
                ctx.run_command([claude, "plugin", "marketplace", "update", market.name],
                                check=False, stdin_devnull=True)
        self._enable_auto_update(ctx)
        wanted = self._plugins()
        for plugin in wanted:
            ctx.run_command([claude, "plugin", "install", plugin.qualified, "--scope", "user"],
                            check=False, stdin_devnull=True)
        # The other half of install_all: what the marketplace stopped listing (or
        # what `exclude` names) goes, or Claude reports it "failed to load" on
        # every start once the marketplace drops it.
        keep = {p.qualified for p in wanted}
        for market in self._marketplaces():
            if not market.install_all or market.listed_plugins() is None:
                continue
            for plugin in enabled:
                if plugin.endswith("@" + market.name) and plugin not in keep:
                    ctx.run_command([claude, "plugin", "uninstall", plugin, "--scope", "user"],
                                    check=False, stdin_devnull=True)
        for server in self._mcp_servers():
            # `mcp add` exits 1 for a name it already has: ask first, so the
            # end-of-run failure list only carries real failures.
            if ctx.run_command([claude, "mcp", "get", server.name], capture_output=True,
                               check=False, stdin_devnull=True, probe=True).returncode == 0:
                continue
            ctx.run_command(self._mcp_add(claude, server), check=False, stdin_devnull=True)

    def _enable_auto_update(self, ctx):
        """Turn on ``autoUpdate`` for every declared marketplace, so Claude
        refreshes it and updates its installed plugins at startup.

        It lives in ``extraKnownMarketplaces.<name>`` in user settings, the entry
        `marketplace add` writes. Add-only like the rest of the seed: an
        ``autoUpdate: false`` someone set stays. Only entries that already exist
        are touched — an entry without its ``source`` would be invalid."""
        if ctx.dry_run:
            logger.info("[DRY-RUN] would set autoUpdate on %d marketplace(s) in %s",
                        len(self._marketplaces()), self.SETTINGS)
            return
        try:
            current = json.loads(self.SETTINGS.read_text())
        except (OSError, ValueError):
            return
        known = current.get("extraKnownMarketplaces") if isinstance(current, dict) else None
        if not isinstance(known, dict):
            return
        turned_on = [m.name for m in self._marketplaces()
                     if isinstance(known.get(m.name), dict)
                     and "autoUpdate" not in known[m.name]]
        if not turned_on:
            return
        for name in turned_on:
            known[name]["autoUpdate"] = True
        self.SETTINGS.write_text(json.dumps(current, indent=2) + "\n")
        logger.info("autoUpdate on for: %s", ", ".join(turned_on))

    @staticmethod
    def _settings_seed():
        """The plane-③ leaves seeded into Claude's settings (ADR-0011 update log,
        2026-10-20). Both make the Bash tool see the .zshenv chain's environment whatever
        the launcher handed down:

        - ``CLAUDE_CODE_SHELL`` pins the tool to zsh. A Claude started by a
          process older than the ``chsh`` — the desktop app's remote server, say —
          inherits SHELL=/bin/bash, whose .bashrc returns for a non-interactive
          shell before ~/.exports or ~/.jc_env.sh is read.
        - ``CLAUDE_ENV_FILE`` re-runs .zshenv after the shell snapshot, whose
          ``export PATH=`` would otherwise put back the process's bare PATH (no
          mise shims, so no ``gh``). See claude-env.zsh."""
        zsh = shutil.which("zsh")
        if not zsh:
            return {}
        return {"env": {"CLAUDE_CODE_SHELL": zsh,
                        "CLAUDE_ENV_FILE": str(HOME / ".config" / "zsh" / "claude-env.zsh")}}

    def _seed_settings(self, ctx):
        """Seed ``~/.claude/settings.json`` leaf by leaf, add-only — the contract
        ADR-0012 gave pi's settings, so ``/config`` and hand edits survive."""
        seed = self._settings_seed()
        if not seed:
            return
        if ctx.dry_run:
            logger.info("[DRY-RUN] would seed %s with %s", self.SETTINGS, seed)
            return
        current = {}
        if self.SETTINGS.exists():
            try:
                current = json.loads(self.SETTINGS.read_text())
            except ValueError:
                current = None
            if not isinstance(current, dict):
                # Claude rewrites this file itself; never move or clobber it.
                logger.warning("%s is not a JSON object; not seeding it", self.SETTINGS)
                return
        if not _seed_missing_leaves(current, seed):
            logger.info("%s already carries the seeded settings", self.SETTINGS)
            return
        self.SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        self.SETTINGS.write_text(json.dumps(current, indent=2) + "\n")
        logger.info("seeded %s with %s", self.SETTINGS, seed)

    @staticmethod
    def _mcp_add(claude, server):
        cmd = [claude, "mcp", "add", "--scope", "user"]
        if server.url:
            return cmd + ["--transport", "http", server.name, server.url]
        # The NAME MUST COME BEFORE -e. `claude mcp add`'s env option is variadic
        # (`-e, --env <env...>`), so a name placed after it is swallowed as one
        # more KEY=VALUE and the whole command dies with "Invalid environment
        # variable format: <name>". The CLI's own example puts it this way round:
        # `claude mcp add my-server -e API_KEY=xxx -- npx my-mcp-server`.
        #
        # Found when the (since removed) agentmemory shim carried an env — the
        # only env-carrying entry this path ever had, since codegraph is
        # delegated. No entry carries an env today, so the order matters for the
        # next one that does.
        cmd += [server.name]
        for key, value in server.env.items():
            cmd += ["-e", "{}={}".format(key, value)]
        return cmd + ["--", server.command] + server.args

    def _instruction_shell(self, ctx):
        """Make sure the shell imports the shared source, keeping whatever the
        owner already wrote. Add-only by construction: the import line is
        prepended, never a rewrite."""
        if ctx.dry_run:
            logger.info("[DRY-RUN] would ensure %s imports %s", self.SHELL, self.IMPORT_LINE)
            return
        self.SHELL.parent.mkdir(parents=True, exist_ok=True)
        if not self.SHELL.exists():
            self.SHELL.write_text(self.SHELL_SEED.format(import_line=self.IMPORT_LINE))
            logger.info("wrote the Claude instruction shell -> %s", self.SHELL)
            return
        text = self.SHELL.read_text()
        if self.IMPORT_LINE not in text:
            self.SHELL.write_text("{}\n\n{}".format(self.IMPORT_LINE, text.lstrip("\n")))
            logger.info("prepended '%s' to %s (existing content kept)",
                        self.IMPORT_LINE, self.SHELL)
            text = self.SHELL.read_text()
        lines = len(text.splitlines())
        if lines > self.SHELL_MAX_LINES:
            logger.warning(
                "%s is %d lines — review it: cross-agent rules belong in %s (ADR-0011)",
                self.SHELL, lines, SHARED_INSTRUCTIONS)

    def plan(self, ctx, add):
        if shutil.which(self.binary):
            add("install", "Claude Code CLI already present — left as is")
        else:
            add("install", "Claude Code CLI from claude.ai/install.sh")
        add("config", "{} marketplace(s) + {} plugin(s) into Claude at user scope: {}".format(
            len(self._marketplaces()), len(self._plugins()),
            ", ".join(p.qualified for p in self._plugins())))
        for server in self._mcp_servers():
            add("config", "MCP server '{}' -> claude mcp add (user scope)".format(server.name))
        if not self.SHELL.exists():
            add("config", "Claude instruction shell {} (imports {})".format(
                self.SHELL, self.IMPORT_LINE))
        elif self.IMPORT_LINE not in _read(self.SHELL):
            add("config", "prepend '{}' to the existing {} (its content is kept)".format(
                self.IMPORT_LINE, self.SHELL))


class PiAgent(Agent):
    """Upstream pi (``@earendil-works/pi-coding-agent``), the toolchain's third
    slot as of ADR-0012 — chosen over the oh-my-pi fork for interoperability, not
    for features.

    pi still leaves sub-agents, memory, plan mode, permission prompts and
    background bash to extensions by design. MCP and codemode are now built in;
    the former adapter is retired. What pi has that omp does not is *presence*: the
    ACP registry, Zed, JetBrains Air, agentic.nvim, Homebrew, nixpkgs, a
    devcontainer Feature, a GitHub Action, several VS Code extensions, seven
    Neovim plugins. omp appears in none of those lists, and — measured on this
    host — its mise-installed binary cannot even be resolved by a process that is
    not an interactive zsh.

    What is projected here, and under which contract:

    - ``~/.pi/agent/AGENTS.md`` → the shared instruction source (plane ①). pi
      loads it as its global context file and concatenates ancestor AGENTS.md /
      CLAUDE.md below it.
    - ``~/.pi/agent/skills`` → the shared loose-skills dir. A **belt, not the
      mechanism**: pi implements the Agent Skills standard and reads
      ``~/.agents/skills`` natively as a global discovery location. (One caveat
      worth knowing: pi ignores root-level ``.md`` files there — only ``SKILL.md``
      directories and nested ``.md`` in grouping folders are discovered.)
    - ``~/.agents/mcp.json`` ← the manifest's MCP servers; Pi's native
      ``~/.pi/agent/mcp.json`` is a symlink to this shared file.
    - ``~/.pi/agent/claude-plugins.json`` ← MARKETPLACES + PLUGINS, the base file
      the repo owns while the machine owns ``claude-plugins.local.json``.
    - ``~/.pi/agent/settings.json`` ← the plane-③ preset, seeded leaf by leaf,
      plus ``packages`` reconciled. **This is the one place ADR-0011's "never write
      an agent's config file" is relaxed**, on the owner's call and with the rule's
      actual protection kept: the contract is *seed*, not *own*.
    - pi-web-access's ``web-search.json`` → the ``web_search`` rename this repo
      wrote while ``pi-web-search`` was declared is now retired out of it again
      (RETIRED_PI_WEB_SEARCH), in both locations it can live
      (PI_WEB_SEARCH_PATHS). Its own store otherwise; not owned.
    - ``~/.pi/agent/npm/package.json`` ← ``allowScripts`` only, the install-script
      review npm 11.19 blocks on. Seeded before ``packages`` is declared so the
      first extension install can build node-pty (PI_NPM_PROJECT_SEED).
    - ``~/.pi/agent/hide-providers.json`` ← the hide rules that keep providers pi
      turns on from ambient environment out of the model picker, since pi itself has
      no provider allowlist (PI_HIDE_PROVIDERS_SEED). Reconciled, not add-only.
    - ``~/.pi/agent/models.json`` ← an unresolvable ``apiKey`` per ambient-env
      provider (PI_MODELS_SEED), which closes the cold-start gap the hide rules
      leave open. Per-provider add-only; the host's own blocks are never touched.

    Nothing here runs ``pi install``: pi installs its own missing packages at
    startup from the seeded array.
    """

    id = "pi"
    binary = "pi"
    description = "pi coding agent"
    config_dir = "~/.pi"

    SKILLS = PI_AGENT_DIR / "skills"
    INSTRUCTIONS = PI_AGENT_DIR / "AGENTS.md"

    def install(self, ctx):
        """``npm install -g --prefix ~/.local --ignore-scripts`` (see PI_NPM_PACKAGE).

        ``~/.local/lib`` is created first: without it npm aborts with
        ``ENOENT … lstat '<prefix>/lib'`` before doing anything, which was found by
        dry-running this exact command on the reference host.
        """
        if shutil.which(self.binary):
            logger.info("pi already present (%s)", shutil.which(self.binary))
            return
        ensure_node_on_path(ctx)
        npm = _npm(ctx)
        if not npm:
            return
        if not ctx.dry_run:
            (PI_NPM_PREFIX / "lib").mkdir(parents=True, exist_ok=True)
        ctx.run_command([npm, "install", "-g", "--prefix", str(PI_NPM_PREFIX),
                         "--ignore-scripts", PI_NPM_PACKAGE],
                        check=False, stdin_devnull=True)

    def project(self, ctx):
        _link(ctx, self.INSTRUCTIONS, SHARED_INSTRUCTIONS)
        _link(ctx, self.SKILLS, SHARED_SKILLS)
        write_shared_mcp(ctx)
        write_pi_claude_plugins(ctx)
        # Before seed_pi_settings: that call is what declares `packages`, and pi
        # installs them on its next startup — allowScripts has to already be there.
        repair_pi_npm_lockfile(ctx)
        seed_pi_npm_project(ctx)
        seed_pi_settings(ctx)
        seed_pi_hide_providers(ctx)
        seed_pi_models(ctx)
        reconcile_pi_web_search(ctx)

    def relink(self, ctx):
        """Re-assert the instruction link after delegated installers have run.

        codegraph appends its usage block to an agent's instruction file and writes
        the result back over the path, which replaces the symlink with a regular
        file. pi is not one of codegraph's targets today, but it reads AGENTS.md
        the same way, so this costs one call and removes a whole class of future
        surprise.
        """
        _link(ctx, self.INSTRUCTIONS, SHARED_INSTRUCTIONS, absorb=True)
        _link(ctx, self.SKILLS, SHARED_SKILLS)

    def plan(self, ctx, add):
        if shutil.which(self.binary):
            add("install", "pi already present — left as is")
        else:
            add("install", "pi via npm -g --prefix {} --ignore-scripts ({}), node from "
                           "mise — the prefix puts it on PATH (~/.path), which mise "
                           "shims are not".format(PI_NPM_PREFIX, PI_NPM_PACKAGE))
        add("install", "{} pi extension(s) declared in {} — pi installs any missing one "
                       "itself at startup, so nothing is `pi install`ed from here: {}".format(
                           len(PI_PACKAGES), PI_SETTINGS.name,
                           ", ".join(pkg.spec for pkg in PI_PACKAGES)))
        for link, target in ((self.INSTRUCTIONS, SHARED_INSTRUCTIONS),
                             (self.SKILLS, SHARED_SKILLS)):
            if _link_is_current(link, target):
                continue
            add("config", "{} -> {}".format(link, target))
            if link.exists() and not link.is_symlink():
                add("backup", "{} -> {}.backup (it is a real file/dir, not a link)".format(
                    link, link.name))
        pi_servers = [s.name for s in MCP_SERVERS if "pi" in s.agents]
        add("config", "{} <- MCP server(s) (shared; Pi native path links here) {}".format(
                          SHARED_MCP, ", ".join(pi_servers)))
        if not _shared_mcp_is_usable():
            add("backup", "{} -> {}.backup (it is not a JSON object, so it cannot be "
                          "merged into)".format(SHARED_MCP, SHARED_MCP.name))
        if not _link_is_current(PI_MCP, SHARED_MCP):
            add("config", "{} -> {} (Pi native MCP path)".format(PI_MCP, SHARED_MCP))
            if PI_MCP.exists() and not PI_MCP.is_symlink():
                add("backup", "{} -> {}.backup (it is a real file)".format(
                    PI_MCP, PI_MCP.name))
        add("config", "{} <- {} marketplace(s) + {} plugin(s) from the manifest (the repo "
                      "owns this base file; the machine owns claude-plugins.local.json)".format(
                          PI_CLAUDE_PLUGINS,
                          len([m for m in MARKETPLACES if "pi" in m.agents]),
                          len(plugins_for("pi"))))
        add("config", "{} <- {} preference key(s), seeded leaf-by-leaf and never "
                      "overwriting a value pi or the owner already set".format(
                          PI_SETTINGS, len(PI_SETTINGS_SEED)))
        for config_path in _pi_web_search_retired_paths():
            add("config", "{} -> drop the retired `web_search` rename this repo wrote "
                          "while pi-web-search was declared; pi-web-access now owns that "
                          "tool name outright".format(config_path))
        escaped = _pi_npm_lockfile_escaped_count()
        if escaped:
            add("config", "{} -> delete it; {} entr(y/ies) have escaped the npm root "
                          "through the ~/.pi symlink, which is what makes npm report "
                          "install scripts as unreviewed. npm rebuilds it".format(
                              PI_NPM_LOCKFILE, escaped))
        add("config", "{} <- hide rule(s) for {}; pi has no provider allowlist, and "
                      "these are the providers it turns on from ambient env (AWS role, "
                      "HF_TOKEN) rather than from a login".format(
                          PI_HIDE_PROVIDERS,
                          ", ".join(r["provider"] for r in PI_HIDE_PROVIDERS_SEED)))
        add("config", "{} <- an unresolvable apiKey for {}; makes pi count them as "
                      "unconfigured even with HF_TOKEN / an AWS role in the environment, "
                      "which the hide rules alone cannot".format(
                          PI_MODELS, ", ".join(sorted(PI_MODELS_SEED))))
        add("config", "{} <- allowScripts for {}; npm 11.19 blocks dependency install "
                      "scripts by default, which silently leaves node-pty unbuilt on "
                      "Linux".format(
                          PI_NPM_PROJECT,
                          ", ".join("{}={}".format(k, "approve" if v else "deny")
                                    for k, v in PI_NPM_PROJECT_SEED["allowScripts"].items())))



# --- orchestration -----------------------------------------------------------


def install_skill_packages(ctx, ids):
    """Project SKILL_PACKAGES onto the selected agents via `npx skills`.

    One CLI call per package, naming every selected agent it targets, at global
    (user) scope with all skills and no prompts. Re-running clean-recreates each
    canonical skill dir in place, so this is as idempotent as the marketplace
    projections. check=False for the same reason theirs are: a network failure
    must not abort the run.
    """
    if not SKILL_PACKAGES:
        return
    ensure_node_on_path(ctx)
    npx = _npx(ctx)
    if not npx:
        return
    for pkg in SKILL_PACKAGES:
        targets = [SKILLS_CLI_AGENT_NAMES[i] for i in ids
                   if i in SKILLS_CLI_AGENT_NAMES and i in pkg.agents]
        if not targets:
            continue
        # --agent is VARIADIC: it consumes every following non-flag argument as
        # one more agent name and does NOT split on commas — verified in the
        # CLI's own parser, and "claude-code,pi" as one token dies with
        # `Invalid agents`. So the names are passed as separate arguments.
        ctx.run_command([npx, "-y", "skills", "add", pkg.source, "--global",
                         "--agent", *targets, "--skill", "*", "-y"],
                        check=False, stdin_devnull=True)


def retire_skills(ctx):
    """Remove skills this repo no longer installs (``RETIRED_SKILLS``).

    The skills track is add-only, so dropping a package from SKILL_PACKAGES
    leaves its canonical directory in SHARED_SKILLS on every machine that
    already applied it. Remove that directory plus any per-skill link an agent's
    own skills dir holds. Claude keeps real symlinks in ``~/.claude/skills``;
    pi's skills dir is itself a link onto SHARED_SKILLS, so the canonical copy
    is all it has and nothing else needs touching there.
    """
    for name in RETIRED_SKILLS:
        canonical = SHARED_SKILLS / name
        links = [d / name for d in (HOME / ".claude" / "skills",
                                    HOME / ".pi" / "agent" / "skills")
                 if (d / name).is_symlink()]
        if not (canonical.is_symlink() or canonical.exists() or links):
            continue
        if ctx.dry_run:
            logger.info("[DRY-RUN] would remove retired skill %s from %s and %d link(s)",
                        name, SHARED_SKILLS, len(links))
            continue
        if canonical.is_symlink() or canonical.is_file():
            canonical.unlink()
        elif canonical.is_dir():
            shutil.rmtree(canonical)
        for link in links:
            link.unlink()
        logger.info("removed retired skill %s (now provided by a plugin)", name)


def provision(ctx, ids, codegraph_installer):
    """Install every selected agent and project the manifest onto it.

    ``codegraph_installer`` is ``installers.components.install_codegraph`` —
    passed in rather than imported so this module stays independent of the
    system-component registry (codegraph is a *necessary* component there, gated
    only by the agent selection).
    """
    if not ids:
        logger.info("no agents selected; skipping the agent toolchain entirely")
        return
    logger.info("agents: %s", ", ".join(ids))
    ensure_shared_root(ctx)

    agents = [Agent.get(i) for i in ids]
    for agent in agents:
        agent.install(ctx)

    # Project BEFORE delegating to codegraph. Its installer writes usage
    # instructions into the agents' instruction files, so with the links already
    # in place its write lands *through* the agent's instruction link — e.g.
    # ~/.pi/agent/AGENTS.md, or ~/.codex/AGENTS.md before Codex was dropped — in
    # the shared source, where cross-agent content belongs, instead of in a file
    # the link would then displace. On the first clean-pod run the order was the
    # other way round and codegraph's text ended up orphaned in AGENTS.md.backup.
    for agent in agents:
        agent.project(ctx)

    # The loose-skills track, AFTER projection so the per-agent skills links
    # onto SHARED_SKILLS already exist and the CLI's symlink step lands on the
    # shared root instead of creating a real dir the links would then displace.
    install_skill_packages(ctx, ids)

    # A retired package's canonical copy shadows the plugin that replaced it, so
    # removal belongs after the installs and runs even when no package is left to
    # install for the selected agents.
    retire_skills(ctx)

    # codegraph installs its own MCP server into the agents it knows, which is
    # why MCP_SERVERS marks it delegated. Only the agents actually selected are
    # named, so a Claude-only run does not configure pi behind the user's back.
    codegraph = codegraph_installer(ctx)
    targets = [i for i in ids if i in CODEGRAPH_TARGETS]
    if codegraph and targets:
        ctx.run_command([codegraph, "install", "--target=" + ",".join(targets), "--yes"],
                        check=False, stdin_devnull=True)
    elif not codegraph and not ctx.dry_run:
        logger.warning("codegraph not found after install; skipping MCP wiring")

    # codegraph writes into the agents' instruction files, so the file links it
    # replaced are restored here — after every delegate has had its turn.
    for agent in agents:
        agent.relink(ctx)


def plan_items(ctx, ids, add):
    """Describe everything ``provision`` would do, through the ADR-0010 ``add``
    callback (section, text, privileged). Read-only."""
    if not ids:
        add("install", "coding agents ({}), mise runtimes, codegraph: SKIPPED (no agent selected)"
            .format(", ".join(Agent.names())))
        return
    add("config", "shared agent root: {} (instruction source) + {} (loose skills)".format(
        SHARED_INSTRUCTIONS, SHARED_SKILLS))
    for agent in (Agent.get(i) for i in ids):
        agent.plan(ctx, add)
    for pkg in SKILL_PACKAGES:
        targets = [SKILLS_CLI_AGENT_NAMES[i] for i in ids
                   if i in SKILLS_CLI_AGENT_NAMES and i in pkg.agents]
        if targets:
            add("config", "skills package {} -> npx skills add --global (agents: {}; "
                          "canonical copies land in {})".format(
                              pkg.source, ", ".join(targets), SHARED_SKILLS))
    retired = [name for name in RETIRED_SKILLS
               if (SHARED_SKILLS / name).exists() or (SHARED_SKILLS / name).is_symlink()]
    if retired:
        add("config", "remove retired skill(s) {} from {} (they now ship in a "
                      "plugin)".format(", ".join(retired), SHARED_SKILLS))
    # pi is not a `codegraph install --target` id, so a pi-only run installs the
    # binary and wires nothing — say that rather than printing an empty list.
    targets = [i for i in ids if i in CODEGRAPH_TARGETS]
    into = (" + its MCP server into: " + ", ".join(targets)) if targets else (
        " (no selected agent is a codegraph --target; pi gets it through {})".format(
            PI_MCP.name))
    if shutil.which("codegraph"):
        add("install", "CodeGraph self-update (codegraph upgrade)" + into)
    else:
        add("install", "CodeGraph from raw.githubusercontent.com/colbymchenry/codegraph"
                       + into)


def main():
    """Print the manifest — the answer to "what do the agents have?"."""
    print("Agents (select with: scripts/setup.py --agents <list>)")
    print("=" * 66)
    for name in Agent.names():
        agent = Agent.get(name)
        print("  {:8} {:22} config: {}".format(name, agent.description, agent.config_dir))
    print("\nMarketplaces")
    for market in MARKETPLACES:
        print("  {:18} {:44} -> {}{}".format(market.name, market.source, ",".join(market.agents),
                                             "  (install_all)" if market.install_all else ""))
    print("\nPlugins")
    for plugin in plugins_for("claude") + [p for p in plugins_for("pi")
                                            if "claude" not in p.agents]:
        print("  {:36} -> {}".format(plugin.qualified, ",".join(plugin.agents)))
    print("\nSkills packages (npx skills add --global)")
    for pkg in SKILL_PACKAGES:
        print("  {:36} -> {}".format(pkg.source, ",".join(pkg.agents)))
    if RETIRED_SKILLS:
        print("\nRetired skills (removed on apply)")
        for name in RETIRED_SKILLS:
            print("  {}".format(name))
    print("\nMCP servers")
    for server in MCP_SERVERS:
        where = "delegated to its own installer" if server.delegated else "projected by CLI"
        print("  {:14} {:34} -> {} ({})".format(
            server.name, server.url or " ".join([server.command] + server.args),
            ",".join(server.agents), where))
    print("\npi extensions (seeded into {}; pi installs them itself at startup)".format(
        PI_SETTINGS.name))
    for pkg in PI_PACKAGES:
        print("  {}".format(pkg.spec))
    print("\nShared roots")
    print("  instructions -> {}".format(SHARED_INSTRUCTIONS))
    print("  loose skills -> {}".format(SHARED_SKILLS))
    print("  MCP (pi)     -> {}".format(PI_MCP))
    print("  bank archive -> {}".format(SHARED_MEMORY_ARCHIVE))


if __name__ == "__main__":
    main()
