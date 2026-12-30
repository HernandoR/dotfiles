# Agent startup policy · P0 review

**Decision requested:** Is a single new Worker session the right boundary for
testing startup changes? Both experiments are inactive. Approval of this text
does not authorize a launch, configuration change or deployment.

Start with [policy.toml](policy.toml). It links the [host restrictions](hosts/managed.toml),
[Worker intent](profiles/worker.toml), [Orca / Claude evidence](harnesses/orca-claude.md) and the
[Not3 / Ferrum source matrix](harnesses/not3-ferrum.md).
These are review inputs only. There is no reader, installer, adapter or sync job
in this draft. It sits outside the managed home tree and leaves runtime-owned
files alone (repository `AGENTS.md:3-7,30-32`).

## How to review a match

1. Require schema 1 on every TOML file. Reject missing references, unknown
   fields, unsupported versions and conflicting declarations. P0 always stops
   at a preview, even if someone flips a flag.
2. Match every listed dimension exactly. A future private host inventory would
   bind an owner-approved alias to a canonical Git common directory. Verify the
   actual checkout root, child relationship, launcher and role independently.
   No path-prefix guesses, wildcard matches or inherited Bot identity. Missing,
   multiple or stale matches leave the launch unchanged.
3. Begin with the existing selection. Host constraints can only narrow it.
   Apply the Worker profile on paper, then at most one explicitly requested
   experiment. Security policy and protected fields always win. Keep the
   selected model and effort. Never substitute a provider or infer a model
   from a role. An unsupported mapping blocks the proposal.
4. A future preview must show the source, scope and before/after value of each
   proposed leaf. Preserve siblings and arrays. Identical values are no-ops.
   Stop on type mismatch, a competing explicit override, unknown ownership,
   or a required dependency. Never copy credentials, approvals or permissions.

**Worked example.** The synthetic `sample` child in `policy.toml` matches the
Worker profile on paper. With no prior cap, the hypothetical delta is
`{"skillListingMaxDescChars":200}`. The actual result is `review-only` with
zero writes and no binding. A Bot, main checkout, second experiment or existing
explicit cap of 300 gets no proposed change.

## Handoff and rollback

A future Not3 agent should read all linked files, report its version
and cite source or help for each possible mapping. Return an English preview
of matches, conflicts, unsupported fields and the smallest reversible scope.
Recheck the pinned source revisions. Runtime support is unverified. Do not infer
compatibility from similar field names. Do not launch, install or synchronize.

Before accepting a revision, parse every TOML file, resolve references inside
this directory, replay the example and exclusions, and check for unexpected
files, links or integration points. Recheck capabilities after any host,
launcher, client or plugin change. Record a new revision for evidence changes
and a new schema version for incompatible semantics. Require separate owner
review before any pilot. P0 rollback is withdrawal of this draft alone.
