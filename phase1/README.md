# Phase 1: a shared pool of external dependencies

`skiff_pool.py` runs a Cargo command for one worktree. External dependencies
come from a shared, read-only pool. Local packages are built in a directory
private to the worktree.

```
python3 phase1/skiff_pool.py POOL DIRECTORY_IN_PROJECT [--max-bytes N] [--incremental-idle-days DAYS] [--refresh] [--debug-deps all|NAME,...] [--report FILE] -- test
```

`shim/cargo` is a `cargo` to put first on `PATH`. It sends `build`, `check`,
`test`, `run` and `clippy` through the tool, with the pool root from
`SKIFF_POOL_ROOT` (default `~/.cache/skiff-pool`), and passes everything else
to the real Cargo unchanged. `SKIFF_POOL_OFF=1` turns it off.

```
export PATH=/path/to/skiff/phase1/shim:$PATH SKIFF_POOL_MAX_BYTES=...
cargo test
```

Every invocation appends one line to `POOL/log.jsonl`: role, fallback reason,
counts and wall time. `trial_report.py POOL` summarises it. `TRIAL.md` says how
the week of daily use is set up.

It grew out of `prototype/external-pool/`, which stays as the measured baseline.

The project is not changed: the tool reads its `Cargo.toml` and `Cargo.lock`
through `cargo metadata` and runs the real Cargo.

## Scope

The worktrees of one repository, whatever their lockfiles. Each distinct set
of inputs (Cargo, rustc, repository, compiler flags from the environment,
debug choice) gets its own pool. Inside a pool, a unit is reused by every
worktree whose lockfile resolves the package and everything it depends on to
the same sources. Sharing across repositories is a follow-up; see "After
phase 1" in `docs/design.md`.

## What it adds to the prototype

| Prototype limit | Now |
|---|---|
| A reader fails on a unit the pool lacks | The pool is extended: a new generation is seeded with hard links to the existing units, the command adds the missing ones, and `current` switches to it |
| A different lockfile is an error | It shares the pool, and the units it has in common |
| Old generations are kept for ever | A generation that is neither current nor held by a reader is deleted |
| No quota | `--max-bytes` covers the whole pool root. Idle worktrees first lose their incremental caches, then units of pools nobody is using and idle private directories are evicted, least recently used first. `--incremental-idle-days` deletes those caches by age. The private directory of a worktree that cannot be found is emptied a day after its last build (`--missing-days`), or first under a quota |
| Only `cargo build` in the dev profile for the host | `build`, `check`, `test`, `run`, `clippy`, in any profile, for the host or another target |
| Unsupported input is an error | Plain Cargo runs in a private build directory instead |
| A failed build discards the generation | Units that Cargo reported complete are kept |
| Artifacts embed the writer's build path | Every pooled build uses Cargo's `trim-paths = "all"` |
| Dependencies carry full debug info | External packages are built without it; `--debug-deps` builds named packages, or all, with full debug info, in a pool of its own seeded from the one without |

## Debugging

Local packages keep the project's debug setting. Paths in debug info are
trimmed, so a debugger started in the workspace root finds local sources by
itself. Started anywhere else, or to see the source of a dependency, give it
the file the tool writes on every run (the report names the directory as
`debugger`, inside the worktree's private directory):

```
gdb -x POOL/private/ID/debugger/gdbinit PROGRAM
lldb -s POOL/private/ID/debugger/lldbinit PROGRAM
```

To read values inside a dependency, build with `--debug-deps NAME` first.

## Checked

`acceptance.py` runs 86 checks on a small fixture: four concurrent worktrees
with different local edits, pool extension, local code staying fresh in the
other trees after an extension, a local compile error, a failing program, a
writer killed before the switch and in mid-build (alone, and together with
Cargo), a second lockfile in the same pool, quota eviction of units, pools and private directories, no build paths in libraries, debug info
for dependencies on request, values read in gdb or LLDB, sources found through the generated debugger
files, and the forwarder (debugger checks are skipped where the debugger is
not installed).

| Where | Result |
|---|---|
| Linux, Cargo 1.97 and 1.100.1 with `RUSTC_BOOTSTRAP=1` (testing only) | 86 of 86 on both |
| macOS, Cargo 1.98.0 with `RUSTC_BOOTSTRAP=1` | 72 of 74 at commit bb14d6a, two skipped for lack of gdb |
| macOS, Cargo 1.100.1 with `RUSTC_BOOTSTRAP=1` | 74 of 76 at commit f634668, two skipped for lack of gdb |
| Linux container on macOS (Colima, virtiofs), Cargo 1.100.1, ordinary user | 60 of 60 at commit cbcd3d8 with no debugger and no wasm target; as root everything falls back |

On a real project on macOS and on a generated project with registry
dependencies on Linux: cold, warm and extended pool, no local rebuild in other
trees after an extension, and recovery from a writer killed in mid-build. The
numbers are in "The phase 1 pool tool on the host and on Linux" in
`docs/measurements.md`.

## Not checked yet

- Power loss, and a writer killed while sealing.
- More than one project sharing a machine-wide pool under a quota.
- The 12 GiB acceptance figure on the measured workload: a first run gave
  12.034 GiB, but 20 of its 32 trees did not build under either tool.

## Known limits

- `--release`, `--profile NAME` and `--target TRIPLE` are pooled, as is a
  target set in Cargo's configuration. The `test` and `bench` profiles by
  name, target specification files and `build-std` are not checked or go to
  the private fallback.
- While a build reads the pool, Cargo's own messages are passed on without
  its progress bar.
- Two Cargo commands in one worktree run one after the other, the second
  waiting for the first to end, tests and programs it runs included. Plain
  Cargo waits only while the first one builds. The tool says when it waits.
- A lockfile that Cargo has to update is updated before the build, by Cargo,
  as the plain command would, unless the command says `--locked` or
  `--frozen`. Where nothing has to change the tool leaves `Cargo.lock` alone;
  plain Cargo sometimes tidies it.
- A string the source builds from `env!("CARGO_MANIFEST_DIR")` still holds the
  absolute path. Trimming cannot change it.
- A worktree whose incremental cache was deleted rebuilds nothing until its
  next edit; that build is then slower once (10.6 s against 3.7 s on one
  project, 34.1 s against 4.5 s on a larger one). Caches are deleted only for worktrees no invocation is using.
- Finished programs stay where plain Cargo puts them, normally `./target`.
  The quota counts those directories, and evicting an idle worktree deletes
  its target directory as `cargo clean` would. A directory without Cargo's
  `CACHEDIR.TAG` is never deleted.
- A Cargo started by the tests or the program of a pooled build is the real
  one and builds as plain Cargo would.
- The generated debugger files map the standard library only if its source
  is installed (`rust-src`).
- A build with nothing to do takes longer than with plain Cargo: 422 ms more
  on the host before `cargo metadata` was cached, 203 ms more after.
- When a git dependency changes revision in a worktree, that worktree gets a
  new build directory and compiles its local packages again once.
- Root is refused and gets a plain build: the pool is protected by file
  permissions. In a container, run as an ordinary user.
- An explicit `--config` on the command line goes to the private fallback, as
  does a `--message-format` other than `human`, `short` and the JSON ones.
- Eviction of units waits until no invocation is using the pool.
- Each debug choice has its own private build directory per worktree, so
  switching recompiles local packages once, and a choice stays on disk until
  the quota evicts it.
- Path trimming needs Cargo's `trim-paths`. The tool finds out with a probe
  build, once per Cargo version; without it the tool warns and builds with
  paths embedded.
- Requires the per-unit build layout, which is nightly-only today.
