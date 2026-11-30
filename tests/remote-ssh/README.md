# Loopback SSH acceptance test (opt-in)

On Linux with `ssh` (OpenSSH client), Python 3.10+ and `uv`:

```sh
uv run --no-project --with 'asyncssh==2.22.0' python tests/remote-ssh/smoke.py
```

Or install `asyncssh==2.22.0` in a disposable virtualenv and run `python tests/remote-ssh/smoke.py`. This is a test-only dependency; the CLI still has no Python package dependencies.

The test starts an unprivileged AsyncSSH server on a random IPv4 loopback port. It generates temporary Ed25519 host and client keys, allows only the intended remote command and client identity, and runs the CLI through **actual OpenSSH**, with a private alias/config and pinned known-host key. It never uses `sshd`, a login account, `ssh-agent` or an existing known-hosts file. The packaged remote CLI and scratch parent have spaces and apostrophes in their paths. A second connection with the wrong pinned key must fail before the remote adapter executes.

The fixture exercises a real indexed SQLite history (without `rr`): initialize, launch, bind source breakpoint, forward/reverse continue, source mapping, Unicode variable evaluation, seek, timeline, disconnect and private scratch cleanup. This is not a test of an external machine, production `sshd`, live rr, Docker or Kubernetes.
