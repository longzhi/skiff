# Phase 1: a shared pool of external dependencies

`skiff_pool.py` runs a Cargo command for one worktree. External dependencies
come from a shared, read-only pool. Local packages are built in a directory
private to the worktree.

```
python3 phase1/skiff_pool.py POOL PROJECT [--max-bytes N] [--refresh] [--debug-deps all|NAME,...] [--report FILE] -- test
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
| No quota | `--max-bytes` evicts idle sub-pools, least recently used first |
| Only `cargo build` | `build`, `check`, `test`, `run`, `clippy` |
| Unsupported input is an error | Plain Cargo runs in a private build directory instead |
| A failed build discards the generation | Units that Cargo reported complete are kept |
| Artifacts embed the writer's build path | Every pooled build uses Cargo's `trim-paths = "all"` |
| Dependencies carry full debug info | External packages are built without it; `--debug-deps` restores it for named packages or all, in a sub-pool of its own seeded from the one without |

## Debugging

Local packages keep the project's debug setting. Paths in debug info are
relative, so start the debugger in the worktree root, or give it the root
(`directory` in gdb, `target.source-map` in LLDB). To step into a dependency,
build with `--debug-deps NAME` first and give the debugger the registry source
directory.

## Checked

`acceptance.py` runs 39 checks on a small fixture: four concurrent worktrees
with different local edits, pool extension, local code staying fresh in the
other trees after an extension, a local compile error, a failing program, a
writer killed before the switch and in mid-build (alone, and together with
Cargo), a second lockfile, quota eviction, no build paths in libraries, and debug info
for dependencies on request.

| Where | Result |
|---|---|
| Linux, Cargo 1.97 with `RUSTC_BOOTSTRAP=1` (testing only) | 39 of 39 |
| macOS, Cargo 1.102.0-nightly | 26 of 26 at commit 2a94f97; the 13 newer checks have not been run there |

On a real project on macOS and on a generated project with registry
dependencies on Linux: cold, warm and extended pool, no local rebuild in other
trees after an extension, and recovery from a writer killed in mid-build. The
numbers are in "The phase 1 pool tool on the host and on Linux" in
`docs/measurements.md`.

## Not checked yet

- Power loss, and a writer killed while sealing.
- More than one project sharing a machine-wide pool under a quota.
- Path trimming and the debug choice on macOS, on a real project, and with LLDB.
- The 12 GiB acceptance figure on the measured workload.

## Known limits

- Dev profile and host platform only. `--release`, `--profile` and `--target`
  go to the private fallback.
- A cold reader shows Cargo's permission error before the pool is extended.
- The quota counts the pool only, not the private directories of worktrees.
  Private directories of deleted worktrees are not cleaned up.
- Each debug choice has its own private build directory per worktree, so
  switching recompiles local packages once, and a choice stays on disk until
  the quota evicts it.
- Path trimming needs Cargo's unstable `trim-paths`; without it the tool warns
  and builds with paths embedded.
- Requires the per-unit build layout, which is nightly-only today.
