# DevPod Codex and Rex recovery

For Linux mewtant with stateRoot `/fsx/hernando/dotfile_home_link_src`, bootstrap
runs the two chezmoi hooks below. Keep this checkout on FSx. These changes
are local to the checkout until deliberately versioned.

* `run_before_08-pod-restore.sh.tmpl` restores missing or empty profiles before
  env links and provisioning. Each profile is staged on local disk, checked
  and renamed into place. A populated directory, including one created by a
  service that started early, is left alone. If all available generations
  are invalid, resolve that failure before continuing. Legacy FSx `.codex`
  is never imported.
* `run_after_49-pod-backup.sh.tmpl` starts a detached, lock-protected timer
  and requests a snapshot. The timer runs every 300 seconds. An uninitialized
  profile is skipped. Reinstall to recover an exited timer. Orca runs separately.

From the dotfiles checkout, use these commands for inspection and maintenance.

```sh
root=/fsx/hernando/dotfile_home_link_src
state="$HOME/.local/state/dotfiles/pod-backup"
cat "$state"/*.last-success
ps -p "$(cat "$state/timer.pid")" -o pid,etime,args
wc -c "$state/errors.log"
uv run --script scripts/pod_backup.py --state-root "$root" --verify
```

The success files hold Unix seconds per profile. Verify restores every ZIP
to private scratch space, checks ZIP CRCs and SQLite integrity, then removes
the scratch data. Replace `--verify` with `--install` to reinstall or omit it
for a single backup. To recover on a fresh, idle pod before starting clients,
use `--restore` then continue bootstrap. For manual recovery of a populated
profile, first stop the timer and relevant clients in a maintenance window,
move the entire existing local directory aside, and retain it until verified.
Run bootstrap to reapply links and restart the timer. Sign in again as needed.
Never unpack a ZIP over an active database.

The private directories `.codex.pod-snapshots` and `.rex.pod-snapshots` each
retain three timestamped ZIPs, newest first by descending filename. Each
has a 512 MiB uncompressed limit and a 50,000 file limit. A temporary
pending file is published after verification. A 10 GiB free-space reserve
applies before writing. Inspect stale success markers if a limit is reached.
Permissions are 0700 for directories and 0600 for archives. ZIPs are
unencrypted and may contain sensitive session history, logs and identity.

Codex covers settings, hooks, local skills, histories, sessions, selected
agent data and versioned SQLite databases. Rex covers host-id, machine-owner,
server snapshot databases and block data, plus terminal snapshots. The
allowlist in `scripts/pod_backup.py` excludes login files, runtime sockets,
locks, symlinks, caches, uploads and staging. Env links recreate AGENTS.md.
SQLite consistency is per database. In-flight file changes and work since
the last completed generation can be lost. No process, SSH forwarding or
live shell is recreated by restoring files.

To disable, move both pod hook templates outside the chezmoi source tree.
Confirm the PID above runs this checkout's `pod_backup.py --loop-fd` process
(the state-root argument precedes the flag), then send TERM to that PID
only. Let any active snapshot finish before removing the script. Keep the
private generations for recovery. Do not stop the Orca timer or reset other
checkout changes.
