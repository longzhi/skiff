# Phase 1: a shared pool of external dependencies

`skiff_pool.py` runs a Cargo command for one worktree. External dependencies
come from a shared, read-only pool. Local packages are built in a directory
private to the worktree.

```
python3 phase1/skiff_pool.py POOL PROJECT [--max-bytes N] [--refresh] [--report FILE] -- test
```

It grew out of `prototype/external-pool/`, which stays as the measured baseline.

## Scope

Worktrees that share one `Cargo.lock`. Each distinct set of inputs (Cargo,
rustc, lockfile, external package set, compiler flags from the environment)
gets its own sub-pool. Sharing across repositories is a planned follow-up; see
"After phase 1" in `docs/design.md`.

## What it adds to the prototype

| Prototype limit | Now |
|---|---|
| A reader fails on a unit the pool lacks | The pool is extended: a new generation is seeded with hard links to the existing units, the command adds the missing ones, and `current` switches to it |
| A different lockfile is an error | It gets its own sub-pool |
| Old generations are kept for ever | A generation that is neither current nor held by a reader is deleted |
| No quota | `--max-bytes` evicts idle sub-pools, least recently used first |
| Only `cargo build` | `build`, `check`, `test`, `run`, `clippy` |
| Unsupported input is an error | Plain Cargo runs in a private build directory instead |
| A failed build discards the generation | Units that Cargo reported complete are kept |

## Checked

`acceptance.py` passes 26 checks on Linux with Cargo 1.97 and
`RUSTC_BOOTSTRAP=1` (to get the per-unit build layout on a stable Cargo, for
testing only): four concurrent worktrees with different local edits, pool
extension, a local compile error, a failing program, a writer killed before the
switch, a second lockfile, and quota eviction.

## Not checked yet

- macOS and the nightly Cargo the prototype was measured on.
- A real project. The fixture has two external packages.
- Whether local packages stay fresh in a worktree after another worktree
  extends the pool.
- A writer killed in the middle of compiling, and two machines' worth of
  concurrent writers.

## Known limits

- Dev profile and host platform only. `--release`, `--profile` and `--target`
  go to the private fallback.
- A cold reader shows Cargo's permission error before the pool is extended.
- The quota counts the pool only, not the private directories of worktrees.
  Private directories of deleted worktrees are not cleaned up.
- No path remapping and no debug info policy yet.
- Requires the per-unit build layout, which is nightly-only today.
