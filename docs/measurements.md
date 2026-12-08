# Measurements

This file records what has actually been measured. Everything else in the design
is a target.

## 2026-12-08: duplication on one developer machine

One macOS machine with APFS. The scan covered the user, shared and temporary
directories. Hard links were merged, and files of equal size were compared by
SHA-256. No file was deleted. Project names are left out.

| Quantity | Value |
| --- | --- |
| Cargo build directories | 53 |
| Cargo.lock files | 254 |
| Build output, logical size | 189.48 GiB |
| Identifiable repositories (worktrees and clones of one remote merged) | 37 |
| Repository x dependency records | 13,857 |
| of which also present in another repository | 11,463 (82.7%) |
| Byte-identical duplicate content, total | 33.34 GiB |
| of which across build directories | 27.34 GiB (14.4% of the output) |
| Exclusive APFS space held by those extra copies | 24.69 GiB |

The 27.34 GiB duplicated across build directories split as follows.

| Where | Size |
| --- | --- |
| Between build directories of the same repository | 19.69 GiB (72%) |
| Confirmed between different repositories | 0.69 GiB |
| In build directories that could not be attributed to a repository | 6.96 GiB |

Dependencies were matched by package name, version, source and, where available,
checksum. The 82.7% therefore measures lockfile overlap. It says nothing about
whether the build configurations were the same.

### What it shows

- Sharing byte-identical artifacts would have saved about 14% of the build
  output on this machine. That is the baseline for phase 1. It is real and it is
  far from an order of magnitude.
- Most of the saving is between build directories of the same repository.
  Directly reusable artifacts between independent repositories were a small
  fraction: at most 7.65 GiB if every unattributed duplicate is counted as
  cross-repository, which is about 4% of the output.
- The same package version in two lockfiles rarely meant the same bytes on disk.
  Features, versions of downstream dependencies, toolchains and compiler options
  all change the artifact. Closing that gap is what function-level sharing is
  for, and nothing here measures how much of it can be closed.

The two percentages have different denominators. One counts dependency records,
the other counts bytes of all build output, including local code, incremental
caches and executables. They show a direction, not a ratio.

### What it does not show

- How the 189 GiB split by kind: libraries, executables and test binaries,
  incremental caches, debug info, build-script output. The disk target depends
  mostly on these, not on sharing.
- For dependencies alone: copies on disk, distinct build units, distinct
  packages. `tools/skiff_scan.py` reports these in its section 2.
- How many copies of local packages exist and how many are identical.

## 2026-12-08: can worktrees share local code on the official toolchain?

Linux, cargo 1.97.0 and rustc 1.97.0. One tiny library package, built in two git
worktrees of the same repository with identical source. This is one small
package and proves only that the mechanism exists.

| Build configuration | Result across the two worktrees |
| --- | --- |
| Default | The `.rlib` files have the same name and different content. They embed each worktree's absolute path. |
| `RUSTFLAGS="--remap-path-prefix=$PWD=."` | The `.rmeta` files are byte-identical. The object code is byte-identical. The `.rlib` files still differ, in an archive member name that carries an incremental-session suffix. |
| The same, plus `CARGO_INCREMENTAL=0` | The `.rlib` files are byte-identical. |

In the same test, the artifacts of a registry dependency built in two different
repositories with the same configuration were byte-identical with no special flags.

### What it shows

Phase 1, which runs on the official toolchain, can share a workspace's own code
between worktrees if paths are remapped and the store addresses object code
rather than archive files. The duplication measured above counts only files that
were already identical, so this would come on top of it. How much it adds on
real projects is not measured.

## Reproduced counterexamples

The three counterexamples from the first review were reproduced by the reviewer
on macOS ARM64 with rustc 1.98.0, and again by the cases in
[acceptance/](../acceptance/README.md) on Linux with cargo 1.97.0.
