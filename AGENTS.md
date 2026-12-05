# Tessera — development notes

## Remote-only compilation

Compilation and TLA+ never run on the development machine. Every `lake build`,
`nix build`, building `nix develop`, and `tlc` invocation runs on a Cloud worker
named at dispatch. The worker name and zone are run state: supply them in the
environment and never commit them.

The toolchain is pinned by `flake.nix`, with `flake.lock` as the single pin. The
devShell provides Python, pytest, Hypothesis, Lean with Lake, a JDK, the TLA+ tools, and
`TESSERA_TLA2TOOLS_JAR` naming the TLA+ tools jar. The locked nixpkgs revision is
`c555305170f8bdcc9d420912c04cdf3d6d61d08c`, which resolves to:

- Python 3.12.16
- Lean 4.35.0 with Lake 5.0.0-src (Lean 4.35.0)
- tlaplus 1.7.4 (TLC 2.19, 08 August 2024)
- OpenJDK 21.0.13.1

Do not pin a version anywhere else. Change `flake.nix` and regenerate
`flake.lock`; the lock is what downstream builds and dispatch read.

## The gate

Run the gate before reporting any result:

```bash
bash scripts/ci.sh
```

It prints the local Python interpreter it uses, runs the Python suite locally,
and then, for every formal directory present, prints the remote version and
entry-point report, followed by that directory's build where a build marker
exists. It exits nonzero when the local suite fails or a remote build fails.

## Formal directories and dispatch

A formal directory is any of `reference/lean`, `reference/tla`, `bundle/lean`,
`bundle/tla` that exists. Its build marker decides whether a build is
dispatched:

- `lakefile.toml` or `lakefile.lean` in a Lean directory — built with
  `lake build`.
- `Tessera.cfg` in a TLA+ directory — checked with
  `tlc -config Tessera.cfg Tessera.tla`.

Presence and the marker are separate. A formal directory makes the gate refuse
without its dispatch environment even when it has no build marker. With all
three variables set, a marker-less directory is reported and skipped for
building — it prints an explicit "no build marker; no build dispatched" line
and does not fail — rather than being silently ignored.

`scripts/ci.sh` refuses with `ci: refused:` and a nonzero exit when any formal
directory is present and any of `TESSERA_WORKER`, `TESSERA_WORKER_ZONE`, or
`TESSERA_GCLOUD_REMOTE` is unset, naming every unset variable. A failed remote
build prints `ci: build failed:`.

To dispatch one directory directly:

```bash
scripts/remote-ci.sh reference/lean -- lake build
scripts/remote-ci.sh reference/tla -- tlc -config Tessera.cfg Tessera.tla
scripts/remote-ci.sh --report reference/lean
```

`scripts/remote-ci.sh` requires the same three environment variables:

- `TESSERA_WORKER` — the worker name; run state, never committed.
- `TESSERA_WORKER_ZONE` — the worker zone; run state, never committed.
- `TESSERA_GCLOUD_REMOTE` — the path to the pack's `gcloud-remote.ts`, run with
  `bun`.

When any of the three is unset it refuses nonzero, naming the missing
variables, before running any external command. It then copies the repository
into a staging directory without `.git`, archives the flake
lock graph to the worker's store, and runs the command inside the archived
devShell with an explicit working directory. `--offline` uses the
already-realised shell and fails on any network access; `--report` prints the
remote versions and `command -v` paths and runs no build.

There is no local fallback. Do not run `lake build`, `tlc`, `nix build`, or a
building `nix develop` locally, not even for a quick check; use the gate or
`scripts/remote-ci.sh`.
