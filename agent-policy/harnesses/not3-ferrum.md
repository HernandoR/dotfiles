# Not3 and Ferrum · capability matrix

Static source inventory only. Paths are relative to the named repository
at the revision shown. No runtime behavior was tested.

| Revision and source | Verified mechanism | Boundary |
| --- | --- | --- |
| Not3 `4625120` · `packages/provider-core/src/server/ProviderAdapter.ts:65` and `packages/provider-acp/src/server/clientPolicy.ts:190` | The adapter boundary selects and invokes providers with `ProviderAdapterV2RuntimePolicy`. Client policy mediates ACP. | No generic skill or plugin visibility field or role/project override was found on this shared contract. Provider-owned subagents remain native to their harness. |
| Not3 `4625120` · `packages/provider-kiro/src/server/acpSupport.ts:77` | Uses the configured executable or `kiro-cli`, ACP v3 flags and the supplied working directory. | Working directory selection alone does not establish skill scope. |
| Not3 `4625120` · `packages/provider-fx/src/server/acpSupport.ts:351` and `:258–339` | Uses a configured executable or `fx`, the `acp` command, working directory and environment. Typed session writes cover model, effort and mode. | These controls are specific to fx. |
| Not3 `4625120` · `packages/provider-fx/src/server/skills.ts:28` and `:227–255` | Resolves project and user skill roots for fx. | Discovery does not establish a visibility override. |
| Ferrum `17f153a` · `src/control.rs:880` and `src/workspace/provider.rs:78` | Selects a configured provider instance for a runnable workspace or `provider_command`. Provider settings carry binary, arguments, home, model, effort, runtime mode and MCP configuration. `TurnSpec` supplies the working directory. | No evidence here of generic Claude settings forwarding. |
| Ferrum `17f153a` · `src/native_subagents.rs:1` | Records provider-reported Codex/native child metadata including model and effort. | This is reporting only. It supplies no child launcher or policy inheritance guarantee. |

**Future proposal only.** Consider an explicit opt-in capability at the typed
`ProviderAdapterV2RuntimePolicy` / launch boundary. Each provider would declare
its own supported keys, scope and limits. Report unsupported requests and
leave the launch unchanged. Require separate evidence for Claude and every
native child path. Never propagate settings across providers implicitly.
