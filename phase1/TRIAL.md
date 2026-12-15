# The week of daily use

The last condition of the phase 1 gate: agents build one real repository
through the tool for a week. See "The phase 1 gate" in `docs/design.md`.

## Setup

Decided on 2026-12-10: the stable toolchain with `RUSTC_BOOTSTRAP=1` for the
pooled builds only, no quota on the first day, incremental caches of
worktrees idle for three days deleted.

In the environment the agents' shells start with:

```bash
export PATH=/path/to/skiff/phase1/shim:$PATH
export SKIFF_POOL_BOOTSTRAP=1
export SKIFF_POOL_INCREMENTAL_IDLE_DAYS=3
```

`phase1` is on the `work` branch only, so `/path/to/skiff` has to be a
checkout of that branch.

A shell that an agent starts is not interactive and does not read `~/.zshrc`.
With zsh the lines belong in `~/.zshenv` and `~/.zprofile` as well, the second
because a login shell may put another `cargo` in front again. Check both ways
of starting a shell from a clean environment, then restart the agent and have
it run `which cargo`:

```bash
env -i HOME="$HOME" zsh -c 'which cargo'
env -i HOME="$HOME" zsh -lc 'which cargo'
```

On the host a day went by with no build through the tool before this was
found: `which cargo` in the terminal showed the forwarder, in the agents it
did not.

The pool root is `~/.cache/skiff-pool` unless `SKIFF_POOL_ROOT` says
otherwise. It needs to be on the same volume as the worktrees for finished
programs to be hard links instead of copies. The tool must not run as root.

`cargo build`, `check`, `test`, `run` and `clippy` then go through the pool.
Everything else, and anything started with `SKIFF_POOL_OFF=1`, is plain
Cargo.

## After the first day

Measure the pool root and set a quota with room above it:

```bash
du -sh ~/.cache/skiff-pool
export SKIFF_POOL_MAX_BYTES=...
```

## During the week

Once, in one worktree, compare with plain Cargo: run the same tests with
`SKIFF_POOL_OFF=1 CARGO_TARGET_DIR=/tmp/plain-check cargo test` and through
the tool, and compare the numbers of tests passed and failed.

## At the end

```bash
python3 phase1/trial_report.py ~/.cache/skiff-pool 7
```

What the gate asks for:

- No wrong result: no build or test outcome that differs from plain Cargo.
- No manual disk cleanup while the quota was set.
- The share of fallbacks, with their reasons.

## What to expect

- The first build in a repository fills the pool and takes as long as a
  plain build. Later worktrees reuse it.
- "the pool lacks a unit this command needs; extending it" is normal: the
  command needs dependencies nobody has built yet, and builds them.
- "private build (...)" means this command was built by plain Cargo without
  sharing. The result is the same; the reason is in the message and the log.
- If a dependency change needs a new lockfile, Cargo updates it before the
  pooled build, as plain Cargo would. With `--locked` the build goes to plain
  Cargo, which refuses.
- A worktree not built for three days loses its incremental cache; its next
  edit builds slower once.
- Scripts that call Cargo by its full path, an IDE with its own Cargo
  setting, and anything running as root are not pooled.

## If something goes wrong

`SKIFF_POOL_OFF=1` in the environment turns the tool off without removing
anything. Deleting the pool root loses nothing but time: every worktree
rebuilds on its next build.
