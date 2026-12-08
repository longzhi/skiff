# Measurements

This file records what has actually been measured. Everything else in the design
is a target. All measurements so far describe today's toolchain; none describes
Skiff, which does not exist yet.

## 2026-12-08: one developer machine

One macOS machine with APFS. The scan covered the user, shared and temporary
directories. Hard links were merged, and files of equal size were compared by
SHA-256. No file was deleted. Project names are left out.

| Quantity | Value |
| --- | --- |
| Cargo build directories | 53 |
| Cargo.lock files | 254 |
| Build output, logical size | 189.48 GiB |
| Build output, allocated blocks | 190.75 GiB |
| Executables and test binaries | 1,683 |
| Identifiable repositories (worktrees and clones of one remote merged) | 37 |

### Where the space goes

| Kind | Logical size | Share |
| --- | --- | --- |
| Libraries (rlib, rmeta and similar) | 78.95 GiB | 41.67% |
| Incremental compilation cache | 36.82 GiB | 19.43% |
| Executables and test binaries | 34.76 GiB | 18.35% |
| Object files (.o) | 31.70 GiB | 16.73% |
| Build scripts and their output | 3.68 GiB | 1.94% |
| Dynamic libraries and proc macros | 2.73 GiB | 1.44% |
| Other | 0.64 GiB | 0.34% |
| Metadata (fingerprints, .d and similar) | 0.19 GiB | 0.10% |
| Separate debug info files | 71.82 KiB | below 0.01% |

Debug info embedded in libraries, object files and executables is counted with
its host file. The last row is only stand-alone debug files.

### External dependencies (registry and git)

| Quantity | Value |
| --- | --- |
| Copies on disk | 21,877 |
| Distinct build units | 9,051 |
| Distinct packages | 1,564 |
| Build units per package, average | 5.79 |
| Size on disk | 67.97 GiB |
| A. One copy per build unit: copies removed | 12,826 (58.63%) |
| A. One copy per build unit: estimated saving, by build-unit name | 36.89 GiB (54.27%) |
| Byte-identical duplicate content confirmed by hash | 20.53 GiB |
| B. One copy per package: estimated saving | 60.46 GiB (88.95%) |
| Gap between A and B | 23.57 GiB |

### Local packages (the workspaces' own code)

| Quantity | Value |
| --- | --- |
| Copies on disk | 1,134 |
| Distinct build units | 777 |
| Size on disk | 11.56 GiB |
| Byte-identical library content | 115.6 MiB, about 1% |

### Lockfile overlap and whole-file duplication

| Quantity | Value |
| --- | --- |
| Repository x dependency records | 13,857 |
| of which also present in another repository | 11,463 (82.7%) |
| Byte-identical duplicate content, all kinds, total | 33.34 GiB |
| of which across build directories | 27.34 GiB (14.4% of the output) |
| Exclusive APFS space held by those extra copies | 24.69 GiB |
| Cross-directory duplicates between build directories of one repository | 19.69 GiB (72%) |
| Cross-directory duplicates confirmed between different repositories | 0.69 GiB |
| Cross-directory duplicates in build directories that could not be attributed | 6.96 GiB |

Dependencies were matched by package name, version, source and, where available,
checksum. The 82.7% measures lockfile overlap. It says nothing about whether the
build configurations were the same.

### What the scan shows

**Sharing dependencies can address about a third of the disk at most.** External
dependency libraries are 36% of the build output. Keeping one copy per build
unit would save 36.89 GiB, which is 19% of all build output. Keeping one copy
per package, an upper bound that function-level sharing cannot fully reach,
would save 60.46 GiB, which is 32%.

**More than half of the disk derives from the workspaces' own code.**
Incremental caches, executables and test binaries, and loose object files add up
to 103 GiB, 55% of the output. Sharing identical files does not touch this part:
only 1% of local package libraries were byte-identical.

**Most dependency compilations were repeats.** 12,826 of the 21,877 dependency
copies are extra copies of a build unit that already exists elsewhere on the
machine. If each copy on disk corresponds to one compilation, close to six in
ten dependency compilations rebuilt something identical. A shared store with
single flight would save that CPU time, not only the disk.

**The same version is usually not the same build.** One package version exists
as 5.79 build units on average. 82.7% of dependency records are shared between
repositories at the lockfile level, while byte-identical artifacts confirmed
between different repositories were 0.69 GiB. The gap between A and B, 23.57 GiB,
is an upper bound on what function-level sharing could add for dependencies. It
includes units built by old toolchains and for other profiles, which
function-level sharing cannot recover.

**Most of today's saving is inside one repository.** 72% of the byte-identical
duplication across build directories was between build directories of the same
repository.

### What it does not show

- **How much of the disk is debug info.** On macOS, debug info stays in object
  files by default, so much of the 31.70 GiB of loose object files is probably
  debug info. This is an inference, not a measurement. To measure it, build one
  large project twice into separate directories and compare:

  ```
  CARGO_TARGET_DIR=/tmp/with-debug cargo test --no-run
  CARGO_TARGET_DIR=/tmp/without-debug CARGO_PROFILE_DEV_DEBUG=false CARGO_PROFILE_TEST_DEBUG=false cargo test --no-run
  du -sh /tmp/with-debug /tmp/without-debug
  ```

- **Why packages have 5.79 build units each.** Section 5 of
  `tools/skiff_scan.py` now attributes the extra units to another toolchain,
  platform, profile, feature set, compiler flags, or upstream-only differences.
  It has been tested on small synthetic projects and has not yet been run on a
  real machine.
- **Why 16 GiB of dependency artifacts have the same build-unit name and
  different bytes.** The estimate by name is 36.89 GiB and the content hash
  confirms 20.53 GiB. A possible cause is paths that differ per build directory,
  such as build-script output directories, embedded in an artifact and then
  propagated to its dependents through recorded crate hashes. This is not
  verified. It decides how phase 1 keys its store: by build-unit identity, or by content.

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

Phase 1, which runs on the official toolchain, can therefore share a workspace's
own code between worktrees if paths are remapped and the store addresses object
code rather than archive files. How much this adds on real projects is not measured.

## Reproduced counterexamples

The three counterexamples from the first review were reproduced by the reviewer
on macOS ARM64 with rustc 1.98.0, and again by the cases in
[acceptance/](../acceptance/README.md) on Linux with cargo 1.97.0.
