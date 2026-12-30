# Orca and Claude Code · evidence for review

CLI evidence comes from local help only. The managed-host observations come
from an earlier read-only inspection. Neither proves an end-to-end settings
override. Recheck the exact installed versions before designing a pilot.

| Surface | Observed support | Limit or open question |
| --- | --- | --- |
| Orca 1.4.323 · `orchestration worker-start --help` | Host, existing or new worktree, agent, model, effort and setup selection | No arbitrary Claude settings flag shown. Setup controls repository hooks. It does not establish policy inheritance. |
| Same Orca · `agent launch --help`, `worktree create --help` | Model, effort, agent and chat or terminal surface | Neither advertises per-launch plugin or skill settings. No assumption of parity with supervised Workers. |
| Claude Code 2.1.353 · `claude --help` | `--settings` accepts JSON or a file. `--setting-sources` selects sources. `--model` and `--effort` exist. | Help does not verify individual keys, merge behavior or Orca passthrough. Preserve the existing sources. |
| Same Claude CLI | `--plugin-dir` loads a plugin. `--mcp-config` supplies servers. `--strict-mcp-config` excludes other configured servers. | None is a targeted plugin opt-out. Avoid dropping project servers. |
| Managed Claude 2.1.358 · two Worker processes | User, project and local sources plus existing inline settings for fast mode and compaction. Workers used Sonnet. | Their actual loaded tools, context and startup latency were unmeasured. Bot processes used Opus. |
| Prior project Bot · local settings | A 200-character listing cap was configured alongside plugin exclusions, manual skill visibility and server denies. | This establishes a Bot setting only. The cap’s isolated effect and Worker support remain unknown. |

## Scope and duplicate registrations

User settings can affect multiple clients of the same installation. Project
`.claude/settings.json` can travel with a checkout. Treat
`.claude/settings.local.json` as checkout-specific and potentially visible to
every Claude session there. The inspected main checkout had local grants and
MCP choices absent from its children. Another project retained its declared
observability servers and instructions in a child. Preserve these distinctions.
Never seed child files from a parent or Bot, edit company repositories, or
replace shared filesystem links. Re-evaluate identity and capabilities after
each new checkout or host rebuild. There is no automatic inheritance here.

In a special working directory the project and user settings resolved to the
same file. The inspected registry contained 21 user and 13 project records,
with four version differences. Eight user-only entries could explain the
reported additional project registrations during startup there. The earlier
write mechanism remains unverified. Compare canonical settings targets and
plugin ID, scope, project root, version and install target against actual
loaded IDs and hook registrations. Extra rows alone cannot prove duplicate
execution. Preserve legitimate installs. Never prune the registry or cache,
and never launch from the shared settings parent to reproduce this.

## Inactive candidates

| Intent | Hypothetical Claude delta | Cost and gate |
| --- | --- | --- |
| `short-listing` | `{"skillListingMaxDescChars":200}` | Short descriptions may hide routing cues. Verify recognition and required skill selection. |
| `optional-suite` | `{"enabledPlugins":{"compound-engineering@compound-engineering-plugin":false}}` | Removes suite workflows. Its 37 skill files on disk do not establish loaded count. Exclude tasks that need the suite. |

A future approved test requires a verified per-session channel that preserves
Orca’s existing inline settings. Merge only the named leaf into a copy, never
append competing flags or replace a whole map. If unavailable, stop. Do not
fall back to user settings, repository files or a different launcher.

The earlier special-directory and Bot snapshots differed in working directory,
model context, tools and settings. Their difference is no savings estimate.
After separate approval, compare one candidate at a time with five alternating
fresh pairs in the same checkout, holding model, effort, versions, account,
cache conditions and task fixed. Compare median ready time and combined
tokens for skills, loaded MCP tools, MCP instructions and memory. Require
at least 10% fewer tokens, at most 5% slower readiness, all twelve required
project skills available, unchanged routing on required tasks, project MCP,
hooks, security and approval behavior, and no unexpected writes. These are
proposed thresholds. On failure discard the session override, verify baseline
on a separately authorized fresh launch and stop rollout.
