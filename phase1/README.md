# Phase 1: a shared pool of external dependencies

`skiff_pool.py` runs a Cargo command for one worktree. External dependencies
come from a shared, read-only pool. Local packages are built in a directory
private to the worktree.

```
python3 phase1/skiff_pool.py POOL PROJECT [--max-bytes N] [--incremental-idle-days DAYS] [--refresh] [--debug-deps all|NAME,...] [--report FILE] -- test
```

It grew out of `prototype/external-pool/`, which stays as the measured baseline.

The project is not changed: the tool reads its `Cargo.toml` and `Cargo.lock`
through `cargo metadata` and runs the real Cargo.

## Scope

Worktrees that share one `Cargo.lock`. Each distinct set of inputs (Cargo,
rustc, lockfile, external package set, compiler flags from the environment,
debug choice)
gets its own sub-pool. Sharing across repositories is a planned follow-up; see
"After phase 1" in `docs/design.md`.

## What it adds to the prototype

| Prototype limit | Now |
|---|---|
| A reader fails on a unit the pool lacks | The pool is extended: a new generation is seeded with hard links to the existing units, the command adds the missing ones, and `current` switches to it |
| A different lockfile is an error | It gets its own sub-pool |
| Old generations are kept for ever | A generation that is neither current nor held by a reader is deleted |
| No quota | `--max-bytes` covers the whole pool root. Idle worktrees first lose their incremental caches, then idle sub-pools and idle private directories are evicted, least recently used first. `--incremental-idle-days` deletes those caches by age. Private directories of deleted worktrees are always removed |
| Only `cargo build` | `build`, `check`, `test`, `run`, `clippy` |
| Unsupported input is an error | Plain Cargo runs in a private build directory instead |
| A failed build discards the generation | Units that Cargo reported complete are kept |
| Artifacts embed the writer's build path | Every pooled build uses Cargo's `trim-paths = "all"` |
| Dependencies carry full debug info | External packages are built without it; `--debug-deps` builds named packages, or all, with full debug info, in a sub-pool of its own seeded from the one without |

## Experimental: one pool per repository

`--experimental-unit-sharing` keys the pool by repository instead of lockfile,
so worktrees with different lockfiles share the units they have in common. It
is the experiment the phase 1 gate starts with; see "The phase 1 gate" in
`docs/design.md`.

## Debugging

Local packages keep the project's debug setting. Paths in debug info are
relative, so start the debugger in the worktree root, or give it the root
(`directory` in gdb, `settings set target.source-map "." ROOT` in LLDB). To step into a dependency,
build with `--debug-deps NAME` first and give the debugger the registry source
directory.

## Checked

`acceptance.py` runs 54 checks on a small fixture: four concurrent worktrees
with different local edits, pool extension, local code staying fresh in the
other trees after an extension, a local compile error, a failing program, a
writer killed before the switch and in mid-build (alone, and together with
Cargo), a second lockfile, quota eviction, no build paths in libraries, debug info
for dependencies on request, and values read in gdb or LLDB (skipped where
neither is installed).

| Where | Result |
|---|---|
| Linux, Cargo 1.97 with `RUSTC_BOOTSTRAP=1` (testing only) | 54 of 54 |
| macOS, Cargo 1.102.0-nightly | 42 of 42 at commit 1e0991f; the newer checks, and a fix to how build directories link into the pool, have not been run there |

On a real project on macOS and on a generated project with registry
dependencies on Linux: cold, warm and extended pool, no local rebuild in other
trees after an extension, and recovery from a writer killed in mid-build. The
numbers are in "The phase 1 pool tool on the host and on Linux" in
`docs/measurements.md`.

## Not checked yet

- Power loss, and a writer killed while sealing.
- More than one project sharing a machine-wide pool under a quota.
- The 12 GiB acceptance figure on the measured workload.

## Known limits

- Dev profile and host platform only. `--release`, `--profile` and `--target`
  go to the private fallback.
- A cold reader shows Cargo's permission error before the pool is extended.
- A string the source builds from `env!("CARGO_MANIFEST_DIR")` still holds the
  absolute path. Trimming cannot change it.
- A worktree whose incremental cache was deleted rebuilds nothing until its
  next edit; that build is then slower once (10.6 s against 3.7 s on one
  project). Caches are deleted only for worktrees no invocation is using.
- Each debug choice has its own private build directory per worktree, so
  switching recompiles local packages once, and a choice stays on disk until
  the quota evicts it.
- Path trimming needs Cargo's `trim-paths`. The tool finds out with a probe
  build, once per Cargo version; without it the tool warns and builds with
  paths embedded.
- Requires the per-unit build layout, which is nightly-only today.
