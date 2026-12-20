# 1Password SSH and opt-in Git signing

Review `just diff` before applying on each machine. The selected public key
is mewtant dev (`home/private_dot_config/git/signing.pub:1`). Confirm its
fingerprint with the owner before using it as a signing identity. GitHub SSH
authentication alone does not establish signing-key registration. Check for
repository overrides with `git config --show-origin --get-all user.signingKey`.
Commit and tag signing stay off by default (config.tmpl lines 58–61).

## Persistent Rex terminals

Rex for Mac 1.0.1 uses the Remote Hosts SSH agent setting to authenticate
the SSH connection. In our tests, selecting 1Password and attaching the GUI
did not start a session forward. Check the [Rex CLI reference](https://www.superlogical.com/rex/docs/reference/cli)
under `rex forward ssh-agent` and `rex forward ls`.

Session agent forwarding requires server API 29 or newer. On API 31 we
connected the GUI through [SSH](https://www.superlogical.com/rex/docs/linux/remote-access)
over loopback with `ForwardAgent yes` and an explicit server socket.
With the app attached to the session, `rex forward ls` was empty and
`ssh-add -l` could not reach an agent. Starting the command below with a
temporary empty agent made the forward active and the same terminal reported
no identities. Stopping it made the agent unreachable again.

On the Mac, replace HOST and SESSION_ID below. Only forward to trusted
accounts. Other processes running as the remote user can use the agent.

```sh
rex_bin=$(command -v rex || echo '/Applications/Rex.app/Contents/Helpers/Rex Server.rex/Contents/MacOS/rex')
"$rex_bin" -S ssh://HOST session ls
"$rex_bin" -S ssh://HOST forward ls -s SESSION_ID
"$rex_bin" -S ssh://HOST forward ssh-agent -s SESSION_ID \
  --agent "$HOME/Library/Group Containers/2BUA8C4S2C.com.1password/t/agent.sock"
```

Keep the last command running locally. It retries dropped connections.
If it exits, rerun it for the same session. A second forward replaces the
first. Leave SSH_AUTH_SOCK untouched in Rex terminals. Check for an active
forward from another local tab and run `ssh-add -l` in the remote pane.
Ctrl-C stops forwarding and Rex may revert to a server agent.

## Verify before retiring any remote keys

Run locally, over ordinary forwarded SSH and inside the original Rex pane
before and after reconnecting. Compare with a second, unforwarded session.
The SSH probe bypasses personal SSH config and selects only the public file.
Check the GitHub username in the greeting (exit status 1 is normal).

```sh
pub="$HOME/.config/git/signing.pub"
ssh-keygen -lf "$pub"
ssh-add -l
ssh -F /dev/null -o BatchMode=yes -o IdentitiesOnly=yes -i "$pub" -T git@github.com
(
  set -e
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  git init -q "$tmp"
  cd "$tmp"
  git commit --allow-empty -S -m 'agent probe'
  echo "probe $(cat "$pub")" > allowed
  git -c gpg.ssh.allowedSignersFile="$tmp/allowed" verify-commit HEAD
  SSH_AUTH_SOCK="$tmp/missing" git commit --allow-empty -S -m negative && exit 1
  echo 'Missing socket rejected'
)
```

Expect SHA256:biNxjCj4NYVSbkpqIp8r+SsRlpHM7ExfS0A2SSxj9gY.
Also audit unattended jobs and normal Git SSH settings before retiring
keys. Ordinary SSH can still select disk identities outside this probe.
