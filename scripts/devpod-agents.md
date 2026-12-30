# DevPod shared instructions
Keep Claude-only rules in ~/.claude/CLAUDE.md (ADR-0011). Consult the matching heading in ~/.agents/devpod-reference.md for review or delegation exceptions, environment troubleshooting, service discovery, AWS identity or lake commands.

<!-- CODEGRAPH_START -->
## CodeGraph
Only if the repo root has .codegraph/, use CodeGraph before grep/find or reading files to understand or locate code. Load deferred codegraph_explore via tool search or run `codegraph explore "<symbol names or question>"`. Name files/symbols for current numbered source and call paths including dynamic dispatch. Otherwise skip it. Only the owner decides to index.
<!-- CODEGRAPH_END -->

## Reviews and delegation
Pullfrog automatically reviews new PRs. Never request/comment for the first review. For every re-review after fixes or stale CHANGES_REQUESTED, mention @pullfrog in a PR comment. Adding the App as reviewer silently fails and pullfrog.yml only runs an ad hoc agent. Even after thread resolution, only a fresh review or repo owner dismissal clears stale status. Agents cannot dismiss it.

Delegate local one-shots via Claude Agent (same cwd/session lifetime). Use sonnet-dev for specified files, behavior and check, opus-highlevel-dev for diagnosis/design, Explore for discovery, opus-review for review. Tell every shared-branch delegate to append commits only, never rewrite or force-push.
Commands plausibly blocking >1 minute, including uncertain runtimes, must run asynchronously via haiku-task or the closest low-cost equivalent. Supply exact command, cwd and required tail/status/numbers. Never foreground sleep-poll. Continue independent work until blocked.

## Environment and services
Never place Python environments, interpreters, bytecode or uv caches on Lustre /fsx (including UV_CACHE_DIR, UV_PYTHON_INSTALL_DIR, UV_PROJECT_ENVIRONMENT, PYTHONPYCACHEPREFIX). Use uv sync/run via the local shim. Report real network .venv directories, never delete them. Pod recreation wipes local caches and venvs. Allow ~1 minute to rebuild. UV_LOCAL_VENV=0 bypasses the shim for one command.
Never fetch *.ts.net. Find a supported <svc>.<namespace>.svc.cluster.local in repo docs/config, then ask if absent. Never contact retired endpoints.

## AWS and DuckLake
Use AWS_PROFILE={profile} from /etc/aws/config via jcc assume for CLI, boto3 and other clients. For iamRole or MLDL_REMOTE_IAM_ROLE use {arn}, never role/{profile}. Prefer awsConfig: true in jcc jobs and select per command. For CodeArtifact, private index/keyring and uv sync/lock unset AWS_PROFILE or use default (DevPod identity). A jcc login prompt for “Current host not found in profiles” indicates jc unavailable. Never log in or ask for login. Retry after a few minutes, report persistent outage.
Lake exception: the usual role lacks mlducklake-tier and jc refuses {lake_refused}. Use /etc/aws/config mlducklake-* profiles, currently AWS_PROFILE={lake_write} for all writes and optionally reads. Default DevPod identity can read (writer tier, no bronze writes).
Only small filtered pinned reads may stay local (few rows/head/one partition). Never scan large tables, S3 lake prefixes or staged candidates locally, including heavy joins, grouping or regex. Use cluster. Default to mldatakit.ducklake.remote.submit for a single lazy Polars plan without Python UDFs where placement permits. Here jc requires dedicated CPU placement and submit lacks it, so use mldatakit:jcc with placementMode: dedicated and CPU-only instanceType (e.g. r8i.4xlarge) for scans. Use jcc for scripts, UDFs, multiple steps, writes or non-Polars tools.
