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

## 2026-12-08: why packages have several build units

The same 53 build directories, rescanned with section 5 of
`tools/skiff_scan.py`, which reads Cargo's fingerprint files. Fingerprints were
readable for 6,277 of the 9,051 dependency build units (69.35%). They cover
1,555 packages at 4.04 units per package. Keeping one unit per package leaves
4,722 extra units holding 14.28 GiB. Each extra unit is counted once, under the
first cause in this order that applies.

| Cause | Extra units | Share of units | Size |
| --- | --- | --- | --- |
| Another toolchain version | 921 | 19.5% | 2.96 GiB |
| Another target platform or crate kind | 374 | 7.9% | 1.09 GiB |
| Another build profile | 2,321 | 49.2% | 4.45 GiB |
| Another feature set | 285 | 6.0% | 1.46 GiB |
| Other compiler flags or configuration | 0 | 0.0% | 0 |
| All of the above equal, upstream dependency fingerprints differ | 821 | 17.4% | 4.32 GiB |
| Total | 4,722 | 100.0% | 14.28 GiB |

### What it shows

- **The build profile is the main cause**, half of the extra units. Machine code
  cannot be shared across profiles. Type-check results can, which is a CPU
  saving and not a disk saving.
- **Different feature sets are a minor cause**, 6% of the extra units.
- **Function-level sharing of dependencies is a small disk lever.** Its
  candidates are the feature and upstream rows: 1,106 units and 5.78 GiB, 40% of
  the extra bytes in the sample. That is the size of the candidate artifacts,
  not a saving. How much of it can be saved depends on which functions the
  different configurations really have in common, and that is not measured.
- **The upstream-only row is the best sample for testing function-level reuse.**
  Everything else about those units is equal.

2,774 units had no readable fingerprint, so the sample shares cannot be applied
to the full 5.79 units per package.

## 2026-12-08: debug info in one large project

One project of 303 packages at a fixed commit, on macOS ARM64 with cargo and
rustc 1.98.0. `cargo test --locked --no-run` was run twice from an empty
directory, once with the default debug settings and once with debug info turned
off for the dev and test profiles. Both runs built the same 303 packages and the
same 20 test executables.

| Configuration | Build directory |
| --- | --- |
| Default debug settings | 3.550 GiB |
| Debug info off for dev and test | 2.171 GiB |
| Reduction | 1.379 GiB (38.85%) |

The 20 test executables shrank from 174.72 MiB to 150.86 MiB, a reduction of
only 23.86 MiB. Nearly all of the difference is in the other artifacts of the
build directory. Counting only final programs or stand-alone symbol files would
badly understate what debug settings cost on disk.

```
CARGO_TARGET_DIR=/tmp/with-debug cargo test --no-run
CARGO_TARGET_DIR=/tmp/without-debug CARGO_PROFILE_DEV_DEBUG=false CARGO_PROFILE_TEST_DEBUG=false cargo test --no-run
du -sh /tmp/with-debug /tmp/without-debug
```

This is one project. It cannot be applied to the whole machine as it stands.

## 2026-12-08: five measurements on the host

Apple M2 Ultra, 24 cores, 192 GiB of memory, macOS 27.0.1, APFS, native arm64.
Existing build directories were only read. New builds went to `/tmp`.

### 1. What existing tools already deliver

Projects A and B resolve 329 and 322 external packages; 216 have the same source
and version. Each configuration built A, B, then two more worktrees of A, each
into its own empty target directory, with any shared cache starting empty. The
four builds request 1,491 external dependency build units in total. Each
configuration was run once, cold.

| Configuration | Units compiled | Effective hit rate | Total time | New exclusive APFS space |
| --- | --- | --- | --- | --- |
| Cargo 1.98.0, default | 1,491 | 0.00% | 204.327 s | 9.646 GiB |
| Cargo 1.98.0 with sccache 0.21.0 | 908 | 39.10% | 208.502 s | 10.315 GiB |
| Cargo 1.102.0-nightly, default | 1,491 | 0.00% | 145.354 s | 6.763 GiB |
| Same nightly, manually shared build directory | 591 | 60.36% | 68.949 s | 3.551 GiB |

The shared configuration sets `CARGO_BUILD_BUILD_DIR` and keeps a separate
`CARGO_TARGET_DIR` per tree. Against the same nightly's default it compiles 900
fewer units, takes 52.6% less time and adds 47.5% less exclusive space. The
independent project B hit 158 of 378 units (41.80%). Each extra worktree of A
hit 371 of 371. The 47.5% holds for this sequence of four builds and is not a
machine-wide disk figure.

sccache hit 45.24% of the Rust requests it could cache, which is 39.10% of all
dependency units. Its total time and disk use were both above the stable default.

As of this date neither `-Z help` on the nightly nor Cargo's documentation
offered a switch for an automatic cross-workspace artifact cache, so that
feature has no measurement here.

Building A and B concurrently with the stable default took 74.360 s against
112.999 s in sequence, a speed-up of 1.52. The concurrent run used 7.87 logical
cores on average, 32.79% of the machine.

**What it shows.** Most of what phase 1 set out to do is available from Cargo's
shared build directory. Two builds at once did not saturate this machine's CPU,
so the case for a global scheduler is not supported by this measurement. Not
measured: several builds writing to one shared build directory at the same time,
and the stable toolchain.

### 2. Why dependency libraries with the same name differ

Nine pairs of `.rlib` files with the same name and different content were
examined with rustc 1.91.1: five packages with a build script and four without.
All 26 pairs of object files were byte-identical. All 9 pairs of `lib.rmeta`,
and the crates' own hashes, differed. Archive member timestamps were all zero.

| What differed | Pairs |
| --- | --- |
| A different `OUT_DIR` path, upstream crate hashes equal | 3 |
| A generated-source path and upstream crate hashes | 1 |
| Upstream crate hashes, no differing path string found directly | 5 |

A controlled rebuild confirmed the propagation. With source and lockfile fixed
and only the output directory changed, the `.rmeta` and own hash of
`serde_core`, `serde` and `serde_json` all changed. With the same path mapping
passed to both builds, so that both output directories map to one location, 3 of
3 whole `.rlib` files were byte-identical.

Swapping the libraries shows the design boundary. After a swap and a recompile
of the consumer, 3 of 9 pairs built and 6 failed with E0460. With the
already-compiled downstream kept, all 9 failed with E0460.

**What it shows.** Object members can be deduplicated by content. Reusing a
whole `.rlib` also requires the metadata identity that its downstream was built
against. The nine pairs come from one pair of worktrees: they establish the
mechanism and do not apportion the machine-wide gap of 16.36 GiB.

### 3. Dependencies without debug info, rebuilt on demand

Project A, 303 packages, 20 test programs, cargo and rustc 1.98.0,
`cargo test --frozen --no-run`.

| Step | Result |
| --- | --- |
| Earlier clean builds for reference | 3.550 GiB with debug info, 2.171 GiB without |
| Debug info for local packages only, cold build | 43.615 s, 2.599 GiB, about 26.8% below the full-debug build |
| Then debug info restored for three dependencies in the same target directory | 46 packages and 74 build units rebuilt, 37.463 s; the directory grew to 4.549 GiB because both sets of artifacts are kept |

LLDB hit all four breakpoints, one in local code and one in each of the three
dependencies, read the expected values, and showed backtraces pointing at the
right local call lines.

**What it shows.** Restoring debug info on demand works on this project. It has
two costs: about 37 s before the first debugging session, and more disk than a
full-debug build unless the superseded artifacts are evicted.

### 4. Path remapping and byte identity

Project B, two worktrees at one commit, cargo and rustc 1.98.0, local libraries
built from an empty target directory.

| Configuration | Identical local object files | Share of object bytes identical |
| --- | --- | --- |
| Default | 0 of 256 | 0% |
| `--remap-path-prefix=$PWD=.` | 255 of 256 | 99.80% |
| The same, plus `CARGO_INCREMENTAL=0` | 15 of 16 | 93.44% |

In all three configurations the whole local `.rlib` and the stand-alone `.rmeta`
were not identical. With remapping, LLDB started outside the worktree showed
source correctly once `target.source-map` pointed at the real source root.

**What it shows.** Deduplication has to work on object members. Comparing whole
`.rlib` files would miss 99.80% of the identical object bytes in this sample.
The denominator is object members, not the whole build directory.

### 5. From saving a change to seeing the new value

Project A, cargo and rustc 1.98.0, warm incremental builds. The return value of
a real leaf function was changed back and forth. Time runs from the completed
save until a single test first prints the expected new value.

| Scenario | Samples | p50 | p95 |
| --- | --- | --- | --- |
| One worktree | 20 | 5.205 s | 5.299 s |
| Four worktrees at once, per response | 80 | 6.489 s | 6.729 s |
| Four worktrees at once, until all four returned | 20 rounds | 6.555 s | 6.933 s |

**What it shows.** A p95 of 0.2 s by the same end-to-end measure needs a speed-up
of 26.5 for one worktree and 33.6 for a response among four. Where the five
seconds go, type checking, code generation, linking or starting the test, has
not been measured.

## 2026-12-08: a shared build directory under concurrency, and where 5 s go

The same host. Existing projects were only read.

### Four worktrees sharing one build directory

Cargo and rustc 1.102.0-nightly. Four worktrees of project A at one commit,
built at the same time from empty directories, each with its own
`CARGO_TARGET_DIR` and all with one `CARGO_BUILD_BUILD_DIR`.

| Worktree | Concurrent build | Waiting for the build directory lock | Dependencies compiled | Sequential build |
| --- | --- | --- | --- | --- |
| A0 | 34.887 s | 33.822 s | 0 | 34.393 s |
| A1 | 34.811 s | 0.000 s | 371 | 0.214 s |
| A2 | 34.957 s | 33.899 s | 0 | 0.218 s |
| A3 | 35.029 s | 33.968 s | 0 | 0.212 s |

Concurrent and sequential runs both took 35.0 s, compiled 371 dependency units
and reused 1,113 of 1,484, with 1.541 GiB of new exclusive space. Four separate
build directories built concurrently took 65.934 s and compiled 1,484 units.
One worktree compiles while the other three wait for the lock: with a shared
build directory the builds are serial.

**A correctness failure.** The four worktrees were then given local source that
prints 40, 41, 42 and 43, and built with a plain `cargo build`. All four builds
succeeded. Run from their own target directories, the programs printed 42, 42,
42, 42. With four separate build directories they printed 40, 41, 42, 43.
`cargo test` showed the same: 9 of 12 reads returned another tree's value.
Rerunning in sequence with unchanged source still gave 3 wrong out of 4.

Case 04 in [acceptance/](../acceptance/README.md) reproduces this on Linux with
cargo 1.97.0 using four copies of one small package.

Stable Cargo 1.98.0 supports `CARGO_BUILD_BUILD_DIR` too. The earlier sequence
A0, B, A1, A2 took 126.875 s, compiled 591 units, hit 900 of 1,491 (60.36%) and
added 4.859 GiB of exclusive space. The independent project B reused 158 of 378
units (41.80%). One trial of the nightly's `-Zfine-grain-locking` had not
finished after 120.7 s with all four processes waiting on file locks; a single
timeout does not establish the cause.

**What it shows.** A shared build directory is safe only for content that is the
same in every tree. It can hand a tree another tree's program while every build
reports success, so exit codes, freshness, signatures and hit rates do not
detect the failure. Only the programs' output does.

### Where the time between saving and seeing goes

Project A, the same leaf function and test as before, stable cargo and rustc
1.98.0, 20 runs per linker after warm-up, order alternated.

| | System linker (Apple ld) | Mach-O LLD 23.1.7 |
| --- | --- | --- |
| Save to new value, p50 | 5.642 s | 6.140 s |
| Save to new value, p95 | 5.719 s | 6.217 s |
| of which the link driver, p50 | 0.329 s | 0.565 s |

The 5.642 s with the system linker break down as follows.

| Step | Time |
| --- | --- |
| Save until the local rustc starts | 0.221 s |
| rustc start until it invokes the link driver | 4.128 s |
| Link driver | 0.329 s |
| Link return until rustc exits | 0.011 s |
| rustc exit until the test runner starts | 0.015 s |
| Runner ready until the new value is read | 0.936 s |

Only one local test crate is recompiled; 372 dependency units stay fresh. Inside
the compiler, one warm edit under `-Ztime-passes` showed macro expansion 1.452 s,
name resolution 0.135 s, type checking 0.164 s, MIR borrow checking 0.051 s,
`codegen_crate` 0.737 s, LLVM passes 0.648 s and serialising the incremental
dependency graph 0.303 s. These timings nest and overlap and cannot be added up.

A warm `cargo check` after the same edit took 1.483 s (median of five).

**What it shows.** Linking is 5.8% of the total and a faster linker made things
slower. Removing linking entirely would leave about 5.3 s. The time is in the
compiler, where macro expansion is the largest single item and type checking is
small, and in 0.94 s between starting the test and reading its output.

## 2026-12-08: macro expansion, start-up cost, and sharing only dependencies

The same host, project A, the same commit and leaf function.

### How much macro expansion can be skipped

rustc 1.102.0-nightly has `-Zcache-proc-macros=yes`. It caches derive proc
macros only, depends on incremental compilation, and does not check that a macro
is pure. 20 runs per configuration after warm-up.

| Configuration | End to end, p50 | End to end, p95 | Macro expansion |
| --- | --- | --- | --- |
| Original location, cache off | 4.954 s | 5.012 s | 1.09 s |
| Original location, cache on | 4.839 s | 5.065 s | 0.96 s |
| Function moved into a small crate without macros, cache off | 4.893 s | 5.000 s | 1.09 s |

The cache saved about 0.13 s of expansion and 0.115 s end to end at p50. Moving
the function did not help: the original test crate was still rebuilt.

Of the 1.45 s of expansion seen earlier on stable 1.98.0, the largest located
part was the built-in `include_str!`: 46.5% of the samples, most of them in
string escaping. The source includes one 1.64 MiB file in 76 places. Embedding
it once reduced the median expansion from 1.387 s to 0.839 s. The end-to-end
effect of that change has not been verified. Proc-macro entry points together
took about 0.22 s, 15% of the expansion.

**What it shows.** Macro expansion was largely a property of this project. The
general finding is that a downstream crate is rebuilt whole after an upstream
body edit.

### Where 0.94 s of test start-up go

Eight freshly linked binaries per group, each run twice in a row, timed from
exec to the test's output.

| Program | First run, p50 / p95 | Second run of the same file, p50 / p95 |
| --- | --- | --- |
| Project A, 699 tests kept | 896.8 / 954.3 ms | 5.18 / 5.98 ms |
| Minimal test printing one line | 340.7 / 387.0 ms | 2.47 / 2.86 ms |

With a suspended start, 922 ms of project A's first run passed between releasing
the process and its first constructor. Everything after that took under 2 ms.
The probes used could not split the 0.9 s between signature checks, paging and
the loader.

**What it shows.** The cost is the first execution of a new binary, before any
application code runs. "First output of a newly linked binary" and "output of
the same binary again" differ by about 0.89 s on this machine and have to be
reported separately.

### Sharing only external dependencies

Neither Cargo's documentation nor the nightly's `-Z help` offers a public
setting that separates the build directory for local and external packages. Two
prototypes were built on the host.

| Prototype | Result |
| --- | --- |
| A. One shared build directory, external units in a common directory, local units and incremental state mapped to a private directory per tree, a write lock held while mapping and running Cargo | The four trees printed 40, 41, 42, 43, and 43, 42, 41, 40 after the values were reversed. 1,484 of 1,484 hits in both rounds. Writes are serialised. |
| B. A private build directory view per tree over one warm, read-only pool of external dependencies, no outer lock | Four trees built at the same time in 7.094 s. All succeeded and printed 40, 41, 42, 43. 371 of 371 hits per tree. The 6,038 pool entries were unchanged in size, permissions and modification time. |

**What it shows.** External units can be shared while local build state stays
isolated, and four concurrent trees each get their own correct result. What was
verified is concurrent reading of a warm pool. Several writers missing the same
unit in a cold pool has not been verified.

## 2026-12-08: first-run cost, Relink Don't Rebuild, a cold pool, and one fix

The same host and project A. First-run tests used Rust 1.98.0, the rest rustc
1.102.0-nightly.

### The first-run cost of a new binary

Terminal has the developer tools exemption. Eight independently linked versions
per configuration, timed from exec to the first correct output.

| Newly linked file | Started by the coding agent, p50 / p95 | Started from Terminal, p50 / p95 |
| --- | --- | --- |
| Minimal test, 0.98 MiB | 308.0 / 347.5 ms | 3.1 / 3.5 ms |
| Medium test, 17.11 MiB | 398.5 / 626.9 ms | 3.1 / 3.6 ms |
| Project A, 86.04 MiB | 901.3 / 973.7 ms | 7.5 / 7.9 ms |
| Project A main program unchanged, only a 409 KiB library replaced | 293.4 / 438.4 ms | 6.0 / 6.2 ms |

Rerunning the same project A binary took 4.9 ms and 5.2 ms at p50. The two
columns compare two launch contexts; the exemption was not toggled within one
terminal as a causal control.

A control followed, in one terminal session with the exemption switched off and
then on, eight newly linked binaries per group.

| Launch condition | Minimal test, p50 / max | Project A, p50 / max |
| --- | --- | --- |
| Terminal, exemption off | 3.1 / 3.7 ms | 8.2 / 11.8 ms |
| Terminal, exemption on | 7.2 / 8.8 ms | 16.1 / 16.9 ms |
| Coding agent's host application, exemption on | 336.5 / 429.0 ms | 919.4 / 1026.8 ms |

**What it shows.** The first-run cost of a new binary on this machine varies
strongly with the launching host. Terminal was fast with the exemption off and
on, and the agent's host application was slow with it on, so the exemption does
not explain the difference. The switch state was confirmed by the operator; what
policy macOS applies to an already running process was not verified
independently. The data does not attribute the 0.9 s to a particular security
check, and it does not show that the exemption makes things slower.

### Relink Don't Rebuild

The switch named by the tracking issue, `public_api_hash`, is not listed by the
nightly's `-Z help`, and `rustc -Zpublic-api-hash=yes` fails with "unknown
unstable option". There is no "enabled" measurement. With the default
configuration, editing a leaf function body in a small crate sent both that
crate and the downstream test crate through rustc again.

### Four worktrees and an empty pool of external dependencies

| Strategy | Total time | External units compiled | Output of the four trees |
| --- | --- | --- | --- |
| One write lock held for the whole Cargo build | 76.821 s | 371, each once | 40, 41, 42, 43 |
| One writer publishes atomically, the others then read concurrently | 54.811 s | 371, each once | 40, 41, 42, 43 |

In the second strategy three trees waited about 40.1 s and then built their
local code concurrently, each hitting 371 of 371 external units. The 4,495 pool
files had the same paths and content hash when sealed and after the readers
finished, and the public entry never pointed at a partial pool. Single runs; no
crash or power loss was injected.

### Embedding one large file once

The 76 inclusions of one 1.64 MiB file were replaced by one test-only constant.
20 alternating runs each after warm-up.

| Version | p50 | p95 |
| --- | --- | --- |
| Original | 4.961 s | 5.015 s |
| Embedded once | 4.322 s | 4.439 s |

The default Rust test suite passed 1,098 of 1,098 on the rewritten version, and
the 84 ignored tests gave the same 49 passes and 35 failures on both versions.

## 2026-12-08: the phase 1 pool tool on the host and on Linux

`phase1/skiff_pool.py`. Single runs throughout.

### Host: macOS, nightly Cargo, project A

macOS 27.0.1, Apple M2 Ultra, APFS, an ordinary user. Cargo and rustc
1.102.0-nightly without `RUSTC_BOOTSTRAP`. Tool at commit 2a94f97, unmodified.
Existing projects were only read; everything new went to `/tmp`.
`phase1/acceptance.py` passed 26 of 26.

Four worktrees of project A at one commit, 371 external units per build.

| Step | Wall time | Result |
| --- | --- | --- |
| Empty pool, four concurrent builds | 47.697 s | One writer compiled 371 units in 36.496 s; three readers, 371 of 371 fresh each |
| Warm pool, four concurrent builds | 1.116 s | Four readers, 371 of 371 fresh each |
| Tree 0 runs `test --no-run` | 32.871 s | Writer; 330 of 372 units reused. The read-only attempt first printed Cargo's permission error |
| Trees 1 to 3 build again, unchanged | 0.949 s | Three readers on the new generation, 371 of 371 fresh; 0 local compiler invocations, counted by a compiler wrapper |

The four programs, run from their own target directories, printed 40, 41, 42,
43. No step fell back to a private build.

**A writer killed in mid-build.** Tree 0 was started with `--refresh` and the
tool alone received SIGKILL at the 188th compiler invocation; Cargo was not
killed. Two generations were on disk. The next build in tree 0 succeeded in
3.761 s as a reader, 371 of 371 fresh, from the generation published earlier,
with 3 compiler invocations for its own local package. Afterwards one
generation remained, with no leftover temporary entries, and the SHA-256 of all
5,150 files matched its manifest.

**Disk**, APFS exclusive bytes, hard links counted once.

| | Size |
| --- | --- |
| Pool root after the steps above | 4.554 GiB |
| of which shared external units | 1.584 GiB |
| of which the four private directories | 2.970 GiB |
| Four separate target directories, same work | 7.793 GiB |
| Difference | 3.238 GiB (41.6%) |

### Linux: stable Cargo, a generated project

Linux x86-64, 4 cores, cargo and rustc 1.97.0 with `RUSTC_BOOTSTRAP=1`, an
ordinary user. One generated package with a local path dependency and real
registry dependencies (188 packages in the lockfile, 130 external units for
`run`, 154 for `test`), in four worktrees whose local dependency returns 0 to 3.

| Step | Wall time | Result |
| --- | --- | --- |
| Plain Cargo, four target directories, concurrent `run` | 98.8 s | 40, 41, 42, 43 |
| Empty pool, four concurrent `run` | 27.1 s | 40, 41, 42, 43; one writer, three readers at 130 of 130 fresh |
| Warm pool, four concurrent `run` | 0.9 s | Four readers; external and local units all fresh |
| Tree 0 runs `test` | 7.5 s | Writer; 127 of 154 units reused |
| Trees 1 to 3 `run` again, unchanged | 0.7 s | Readers; 130 of 130 external and 2 of 2 local units fresh |

After `run` and `test` in all four trees, plain Cargo held 2.898 GiB and the
pool root 1.203 GiB, of which 0.565 GiB shared.

A `--refresh` writer in tree 0 was killed after its first external unit, once
alone (Cargo kept running) and once together with Cargo and rustc. Both times
the published generation stayed current, all four trees then printed their own
value as readers, and one generation remained. Tree 0 rebuilt its 2 local
units; the other trees rebuilt nothing.

### What it shows

- **Extending the pool did not rebuild local code in the other worktrees**, on
  either system. This was the result that would have forced a design change.
- **A killed writer left the pool usable** in the three ways tried. The
  interrupted tree recompiled its own local code afterwards; why has not been
  examined. Power loss was not tested.
- **The private directories are now the larger part**: 2.970 of 4.554 GiB on
  the host. Sharing external units does not touch them.
- The disk figures are for four worktrees of one project. They are not the
  12 GiB acceptance figure, which is defined on the 53 build directories.

## 2026-12-08: path trimming and the debug info policy in the pool tool

Linux x86-64, 4 cores, cargo and rustc 1.97.0 with `RUSTC_BOOTSTRAP=1`, the
generated project of the previous section. Single runs. Not yet run on the host.

The tool now passes two settings to every pooled build: Cargo's unstable
`trim-paths = "all"`, and `debug = false` for each external package by name.
`--debug-deps NAME,...` or `--debug-deps all` leaves debug info on for those
packages; each choice has its own sub-pool, seeded with hard links from a
sub-pool that differs only in this choice.

**Paths.** With `trim-paths = "all"` and `CARGO_INCREMENTAL=0`, two worktrees
with the same source, built by plain Cargo into separate directories, produced
byte-identical `.rlib`, `.rmeta` and `.o` files for local and external packages
alike, and byte-identical executables. In the pool, after all the steps below,
no `.rlib`, `.rmeta` or `.o` file outside the incremental caches contained a
worktree path or a pool path. Without `CARGO_INCREMENTAL=0`, which the tool does
not set, the identity of local artifacts was not measured.

**A wildcard is wrong here.** `profile.dev.package."*".debug = false` also
removed the debug info of the local path dependency, which is not a workspace
member: the debugger stopped in it without line information. The tool therefore
names the external packages one by one.

**Disk**, the same work in each row: `run` and `test` in four worktrees.

| Configuration | Total | Shared units | Private directories |
| --- | --- | --- | --- |
| Plain Cargo, four target directories | 2.898 GiB | | |
| Pool, before this change | 1.203 GiB | 0.565 GiB | 0.638 GiB |
| Pool, paths trimmed, dependencies without debug info | 0.507 GiB | 0.324 GiB | 0.183 GiB |

**Debug info on demand**, in one worktree, after the above.

| Step | Time | External units reused | Pool root afterwards |
| --- | --- | --- | --- |
| `--debug-deps tokio,serde_json,regex`, `run` | 9.8 s | 119 of 130, from the sibling sub-pool | 0.614 GiB |
| Back to the default, `run` | 0.4 s | 130 of 130, local units fresh | 0.614 GiB |
| `--debug-deps all`, `run` | 26.4 s | 1 of 130 | 1.162 GiB |

Each debug choice recompiled the worktree's local packages once, because the
private build directory is per sub-pool.

**Debugger**, gdb started in the worktree root. With the default, a breakpoint
in the local path dependency was hit with file, line and source text, and a
function of `tokio` was not known to the debugger. After `--debug-deps tokio`
the breakpoint in `tokio` was hit with its argument, source lines and a
backtrace into the local `main`; the registry source directory was given to gdb
with `directory`. Started from another directory, gdb did not find the local
source until given the worktree with `directory`.

### What it shows

- On this project the two settings cut the pool root by 58%, and most of that
  came out of the private directories: executables linked against
  dependencies without debug info are smaller.
- Debugging local code works unchanged from the worktree root. Debugging inside
  a dependency costs one rebuild of that package and its dependents first.
- Every debug choice that has been used stays on disk until the quota evicts
  it. Nothing removes it sooner.
- One generated project on Linux. The host, a real project and LLDB are not
  covered.

## 2026-12-08: the path and debug policy on the host, at commit 09c060e

macOS 27.0.1, Apple M2 Ultra, APFS, an ordinary user, cargo and rustc
1.102.0-nightly without `RUSTC_BOOTSTRAP`, Apple LLDB 2103. Tool unmodified.
Single runs. Project A in four worktrees at one commit, with a small local path
dependency added whose return value differs per tree.

**Two defects in the tool at that commit.**

- *Path trimming was not applied.* The tool looked for `trim-paths` in
  `cargo -Z help`. This nightly does not list it, yet accepts
  `--config 'profile.dev.trim-paths="all"'` and then passes
  `--remap-path-prefix` to rustc. Every run printed the tool's warning and built
  with paths embedded. Of 7,302 `.rlib`, `.rmeta` and `.o` files under the pool
  root, 6,195 contained a worktree path and 7 a pool path.
- *`--debug-deps` did not give variables.* The named packages inherited the
  project's debug level, which on this nightly was `line-tables-only` for a
  minimal dev build. In three dependencies LLDB hit the breakpoints and showed
  the right source lines, and reported no variable information.

`phase1/acceptance.py` passed 33 of 39 and stopped at the path check. Continued
past failures it passed 36 of 39; the other two failures searched for the ELF
section name `.debug_info`, which Mach-O spells differently.

**Sharing still held.** Dependencies were built without debug info.

| Step | Wall time | Result |
| --- | --- | --- |
| Empty pool, four concurrent builds | 47.409 s | One writer, 371 units; three readers at 371 of 371 |
| Warm pool, four concurrent builds | 1.145 s | Four readers; external and local units all fresh |
| Tree 0 runs `test --no-run` | 32.307 s | Writer; 330 of 372 reused |
| Trees 1 to 3 build again | 1.010 s | Readers; 371 of 371 external and 4 of 4 local units fresh |

The four programs printed 40, 41, 42, 43. No fallback to a private build.

| Disk, APFS exclusive bytes | Total | Shared units | Private directories |
| --- | --- | --- | --- |
| Four separate target directories (earlier run) | 7.793 GiB | | |
| Pool, dependencies with debug info (earlier run) | 4.554 GiB | 1.584 GiB | 2.970 GiB |
| Pool, dependencies without debug info | 3.750 GiB | 0.808 GiB | 2.941 GiB |

**Debugger.** With the default, LLDB started in the worktree root stopped in a
local function at the right line, stepped, and showed the caller correctly;
local variables were not readable. Whether plain Cargo gives variables for the
same project on this nightly was not checked, so this is not attributed to the
tool. `--debug-deps` for three dependencies took 27.140 s, reused 320 of 371
units from the default sub-pool and added 0.735 GiB. Going back to the default
took 0.608 s with nothing rebuilt.

### What it shows

- **Dropping dependency debug info halved the shared part and left the private
  directories as they were** (2.970 to 2.941 GiB). The large drop in private
  directories seen on Linux did not appear on macOS. The private directories
  are 78% of the pool root here.
- The 12 GiB figure is still not measured. Under the assumption that some share
  of the 190.755 GiB behaves like these four worktrees, about 12% of it would
  have to; that share has not been measured.
- Both defects are fixed after this run: trimming is detected by a probe build,
  and `--debug-deps` gives the named packages full debug info. The fixes have
  been run on Linux only.

## 2026-12-08: the host again, at commit 1e0991f

The same host, toolchain and project A as the previous section, a new pool,
tool unmodified, single runs. `phase1/acceptance.py` passed 42 of 42, with the
three debugger checks run in LLDB.

| Step | Wall time | Result |
| --- | --- | --- |
| Empty pool, four concurrent builds | 46.554 s | One writer, 371 units; three readers at 371 of 371 |
| Warm pool, four concurrent builds | 1.149 s | Four readers; external and local units all fresh |
| Tree 0 runs `test --no-run` | 32.312 s | Writer; 330 of 372 reused |
| Trees 1 to 3 build again | 0.995 s | Readers; 371 of 371 external and 4 of 4 local units fresh |

The four programs printed 40, 41, 42, 43. No trimming warning and no fallback.
Pool root 3.711 GiB: 0.807 GiB shared, 2.904 GiB private.

**Paths.** Of 7,302 `.rlib`, `.rmeta` and `.o` files outside the incremental
caches, none contained a pool path and 3 contained a worktree path. All 3 are
local test objects whose source builds a path from
`env!("CARGO_MANIFEST_DIR")`: the program asks for the absolute path, and
remapping does not and should not change that.

**Debugger.** A control with plain Cargo on the same nightly, in an empty target
directory, gave the same result as the tool for local code: breakpoint and
lines correct, variables not readable. The missing local variables come from
the project's debug level under this toolchain, not from the tool. Started
outside the worktree, LLDB showed local source after
`settings set target.source-map "." <worktree>`.

`--debug-deps` for three dependencies: 28.092 s, 320 of 371 units reused from
the default sub-pool, pool root up by 0.755 GiB. LLDB read the expected value
at a breakpoint in each of the three. Showing their source needed one mapping
from the trimmed registry prefix to the registry source directory.

**What the private directories hold**, four trees, APFS exclusive bytes.

| Kind | Size | Share |
| --- | --- | --- |
| Incremental caches | 2.089 GiB | 71.95% |
| Executables and test binaries | 0.812 GiB | 27.95% |
| Everything else | 0.003 GiB | 0.10% |

Tree 0, which also built the tests, holds 1.139 GiB of incremental cache; the
others 0.317 GiB each. 0.608 GiB of the incremental figure is 6,187 object
files that are also hard-linked from outside the cache, so deleting the caches
alone would free less than the table suggests. Nothing was deleted; the
recoverable amount is not measured.

### What it shows

- Path trimming and debug info on request work on the host as they did on Linux.
- **The incremental caches are now the largest single item**: 2.089 GiB of a
  3.711 GiB pool root, against 0.807 GiB for all shared dependencies. They are
  per worktree and are not shared by anything in phase 1.

## 2026-12-08: how far a pool per lockfile reaches, and what incremental caches cost

The same host. Read-only for the 53 build directories of the first scan; the
experiment used copies in `/tmp`.

### The 53 build directories, grouped

All 53 still exist; 52 have the same allocated size as in the first scan. The
workspace root and `Cargo.lock` were found for all 53. Groups use the lockfile
as it is on disk today; the lockfile at the time of each build was not kept.
"Estimated" below means: units with the same name (package name plus Cargo's
16-digit build hash) are assumed interchangeable and the largest copy is kept.
Nothing was built or compared byte by byte to confirm that.

| Grouping | Measured | Estimated saving on external dependency artifacts |
| --- | --- | --- |
| Same `Cargo.lock` | 35 distinct lockfiles; 32 directories share one with at least one other (10 pairs, 4 groups of three) | 7.401 GiB |
| Same `Cargo.lock` and same rustc | 11 pairs, 22 directories, holding 22.965 GiB of external artifacts; 10 of the pairs have units in common | 5.954 GiB |

The pool's key also contains the Cargo version, the external package set,
compiler flags and the debug choice, which the old directories do not record.
None of the 53 was built by a nightly. So 22 of 53 is a count of candidates,
not a hit rate of the tool.

35 directories could be attributed to 10 repositories; the other 18 could not.
Seven repositories have two or more directories, 32 in all, forming 163 pairs:
12 with the same lockfile and 151 with different ones.

| Pairs of directories, same rustc | Pairs | With units in common | Units in common, where any |
| --- | --- | --- | --- |
| Same repository, different lockfile | 151 | 51 | Median 407 units, 60.16% of each side |
| Different repositories | 98 | 74 | Median over all pairs 14 units, 3.52% of each side |

Estimated saving over the 35 attributed directories, same rustc throughout, as
the boundary is widened:

| Units may be shared | Estimated saving | Added |
| --- | --- | --- |
| Within a repository, same lockfile | 3.992 GiB | |
| Within a repository, across lockfiles | 23.603 GiB | 19.611 GiB |
| Across repositories too | 24.312 GiB | 0.709 GiB |

### Incremental caches, project A, four worktrees

A new pool built by the tool as in the previous section: pool root 3.704 GiB,
of which 2.897 GiB private. Single runs.

| Action | Result |
| --- | --- |
| Delete the incremental cache of a tree that had run `build` | 0.222 GiB freed |
| Delete the incremental cache of the tree that had also run `test --no-run` | 0.810 GiB freed |
| Build again, source unchanged, in either tree | 0.6 s, everything fresh; the cache did not come back |

| Build after editing one leaf function | Time |
| --- | --- |
| Incremental cache kept | 3.710 s |
| Incremental cache deleted beforehand | 10.593 s |
| `CARGO_INCREMENTAL=0` throughout | 8.939 s |

With `CARGO_INCREMENTAL=0` a tree built from nothing in 9.676 s and its private
directory was 0.221 GiB instead of 0.448 GiB.

### What it shows

- **A pool per lockfile cannot reach 12 GiB on this workload.** Its estimated
  ceiling is 5.954 GiB.
- **The boundary that matters is the lockfile, not the repository.** Sharing
  units across lockfiles inside one repository is estimated at 19.611 GiB more;
  going across repositories adds 0.709 GiB to that. Both are estimates from
  unit names and need real builds to confirm.
- **Deleting the incremental cache of an idle worktree is cheap**: nothing is
  rebuilt until the next edit, which then took about 7 s longer, once.
- **Turning incremental compilation off costs every edit**: 8.9 s against 3.7 s.

## 2026-12-08: two lockfiles in one pool, and a defect it exposed

Linux x86-64, cargo and rustc 1.97.0 with `RUSTC_BOOTSTRAP=1`, the generated
project with registry dependencies. Tool with `--experimental-unit-sharing`,
which keys the pool by repository instead of lockfile. Single runs. Not yet run
on the host or on a real project.

Tree 1 had two packages downgraded, so its lockfile differs from tree 0's.

| Step | Time | Role | External units fresh |
| --- | --- | --- | --- |
| Tree 0 `run`, empty pool | 24.6 s | Writer | 0 of 130 |
| Tree 0 `test` | 7.7 s | Writer | 127 of 154 |
| Tree 1 `run`, the other lockfile | 6.5 s | Writer | 122 of 130 |
| Tree 1 `test` | 3.6 s | Writer | 153 of 154 |
| Each tree again | 0.5 s | Reader | All, and all local units |

Program output and test results equalled plain Cargo in separate target
directories. No E0460. One generation, 0.370 GiB.

**Cargo's unit directory does not separate git revisions.** In the acceptance
fixture, two revisions of one git dependency got the same unit directory. Cargo
noticed the unit was stale and tried to rebuild it in place, which the
read-only pool refused, and the build fell back to plain Cargo: a correct
result with nothing shared. The pool now names a package's directory after its
exact source and those of all its dependencies. Estimates made from unit names
alone, such as the 19.611 GiB above, count such units as shareable.

**A defect in the tool as it was until now.** A unit whose source includes a
file generated by its build script records that file by absolute path, through
the build directory of whichever worktree compiled it. Each worktree's build
directory linked into one specific generation. Once another worktree extended
the pool and the old generation was removed, or the compiling worktree's private
directory was cleaned up, the recorded path no longer resolved; Cargo then
treated the unit as stale for every other worktree, could not rebuild it in the
read-only pool, and the tool fell back to plain Cargo. Results stayed correct
and sharing stopped. The first fixture did not include generated code and the
host runs happened to leave the links valid, so nothing showed it. Links now go
through the pool's current generation, stale ones are repaired by any run, and
emptying a private directory keeps its links. The fixture's dependencies now
include generated code. Not yet rerun on the host.

## 2026-12-08: two lockfiles of project A on the host, and the pool key

Reported by the host operator at commit e294ffd. macOS on arm64 (M2 Ultra),
stable Cargo and rustc 1.98.0 with `RUSTC_BOOTSTRAP=1`, ordinary user. Trees,
plain targets and the pool on one APFS volume in memory, so the times are not
comparable with earlier ones on SSD. All times are single runs.
`acceptance.py` passed 54 of 54 there.

Two adjacent commits of project A in two worktrees. Lockfile X has 259
packages, lockfile Y 273: Y adds 14 registry packages and changes none. No git
dependencies. Tool with `--experimental-unit-sharing`.

| Step | Tree | Wall | Role | External fresh |
| --- | --- | --- | --- | --- |
| First `build` | X | 13.6 s | writer | 0 of 227 |
| First `build` | Y | 5.5 s | writer | 227 of 239 |
| `test --no-run` | Y | 1.7 s | reader | 239 of 239 |
| `build`, nothing changed | X, Y | 0.55 s each | reader | all |
| Concurrent `build` after one local edit each | X, Y | 1.25 s each | reader | all |
| `build` after deleting worktree X | Y | 0.69 s | reader | 239 of 239, local 2 of 2 fresh |

- Test subset (two tests that need no external service) and program output
  were the same as plain Cargo in both trees, before and after the edits.
- No E0460, no permission error, no fallback in any step.
- Pool root 0.757 GiB against 1.784 GiB for the two plain targets, 57.55%
  less. That figure includes the debug policy and is not the effect of sharing
  across lockfiles alone.
- After deleting worktree X the report listed its private directory as
  evicted and tree Y still hit every unit: the link fix holds on macOS.

### What it shows

- **Units compiled under one lockfile are reused under another** on a real
  project, for the case "packages added, none changed". An upgraded package
  and a git dependency at a new revision were not covered on the host; both
  are covered on Linux by the fixture and the generated project.
- **The experiment found a defect in the experimental pool key.** The two trees
  got two pools, the second seeded from the first with hard links, because the
  key still held the list of per-package debug settings, which differs
  whenever the package set differs. Reuse happened through seeding, not
  through one pool. Fixed below.

## 2026-12-08: one pool per repository by default, with eviction by unit (Linux)

The key now holds the rule for debug info, not its expansion per package, so
all lockfiles of a repository map to one pool. The switch is gone; this is the
only mode. Under a quota, units are evicted least recently used first, and
units last used by the same invocation go together.

Linux, Cargo 1.97 with `RUSTC_BOOTSTRAP=1`, the generated project with 188
lockfile packages, two worktrees whose lockfiles differ in two package
versions. Single runs.

| Step | Wall | Role | External fresh | Pool |
| --- | --- | --- | --- | --- |
| Tree 0 `run`, cold | 24.6 s | writer | 0 of 130 | |
| Tree 0 `test` | 7.9 s | writer | 127 of 154 | |
| Tree 1 `run`, other lockfile | 6.7 s | writer | 122 of 130 | same pool |
| Tree 1 `test` | 3.8 s | writer | 153 of 154 | 0.370 GiB, one generation |
| Tree 0 `run` with a quota one third of the pool below the total | 0.5 s | reader | 130 of 130 | 0.276 GiB |
| Tree 1 `test` afterwards | 8.2 s | writer | 120 of 154 | |
| Tree 0 `test` afterwards | 3.8 s | writer | 153 of 154 | |

Results equal plain Cargo in both trees. No fallback after the eviction.

A first version evicted single units in order of use and broke: Cargo rebuilt
an evicted dependency and then wanted to rewrite the unit that depended on it,
which is sealed, so the writer failed and the tool fell back. Evicting
everything up to a point in time, with one time per invocation, never keeps a
unit without its dependencies. Not run on the host.

### The forwarder and the debugger files (Linux)

Same day, same machine. `shim/cargo` first on `PATH` and the files
`debugger/gdbinit` and `debugger/lldbinit` that the tool writes per worktree.
On the fixture, gdb 15 and LLDB 18 started in `/` list the source of a local
function and of a git dependency with the file and not without it. On the
generated project gdb lists a registry dependency's source the same way.
Standard library sources were not checked: `rust-src` is not installed here.
Not run on the host.

## 2026-12-08: the four tool changes on the host, at commit da3c3e8

Reported by the host operator. macOS on arm64, stable Cargo and rustc 1.98.0
with `RUSTC_BOOTSTRAP=1`, ordinary user, everything in `/tmp`. The same two
lockfiles of project A as before (X: 259 packages, Y: 273).

- `acceptance.py`: 64 passed, 0 failed, 2 skipped (no gdb; the LLDB
  counterparts ran).
- **One pool.** X `build` writer 0 of 227, Y `build` writer 227 of 239, both
  `test --no-run` readers with everything fresh. One pool, one generation, no
  seeding. Test subset equal to plain Cargo in both trees.
- **Eviction of units.** Tree X built with a quota one third of the pool
  below the total: tree Y's private directory and target directory and the 12
  units only Y uses (15,396,864 bytes) were evicted. The total stayed
  10,108,928 bytes over the quota and the tool said so: everything left was in
  use by that build. Afterwards four builds in both trees ran without
  fallback or permission error; Y rebuilt its 12 units; tests equal to plain
  Cargo.
- **Target directories under the quota.** With a quota that fits only tree Y,
  a build in Y deleted X's private directory and X's whole target directory
  and kept its own. X then rebuilt in 3.3 s with all 227 external units fresh
  and both local units recompiled; program output byte-identical to plain
  Cargo.
- A target directory held 20,480 bytes of its own on APFS: the finished
  programs are hard links into the build directory.
- **Forwarder.** From a subdirectory and from the root the same private
  directory was used. `metadata`, `--version` and `fmt --check` gave
  byte-identical output with and without it and added no log line.
  `build --release` was logged as a fallback with its reason. The program was
  in `./target/debug`, and `git status` stayed clean.
- **LLDB started in `/`.** Without the generated file no source lines, with it
  source lines for a local function and for a standard library function
  (`rust-src` installed). Local variables were readable either way.
- **Overhead of a build with nothing to do**, median of five: 560 ms through
  the tool against 138 ms with plain Cargo, 422 ms more.

### What was done about the overhead

Measured on Linux on the generated project, the largest part was `cargo
metadata` (173 ms of about 415 ms), followed by four small questions to the
toolchain. Both are now kept between runs: the metadata per worktree until
the lockfile, a local manifest, a Cargo configuration file or Cargo's
environment changes, the toolchain facts per Cargo version. On Linux, three
runs each: about 310 ms through the tool against about 172 ms with plain
Cargo, where it was about 480 ms before. Not measured on the host.

## 2026-12-09: the 12 GiB measurement on the host, first run

Reported by the host operator at commit 019495f. macOS on arm64, stable Cargo
and rustc 1.98.0 with `RUSTC_BOOTSTRAP=1`, ordinary user. `acceptance.py`: 64
passed, 2 skipped for lack of gdb. A build with nothing to do: 344 ms through
the tool against 141 ms with plain Cargo (560 against 138 before the caching).

The 32 build directories of the seven repositories that have two or more, 26
distinct repository-and-commit pairs. The commit each old build directory was
built from is not recorded, so each tree was checked out at the current HEAD
of its source directory; both groups start from the same source and lockfile.
Each tree ran `build` and `test --no-run` in the dev profile. Plain group: one
empty target per tree. Tool group: one new pool root, no quota. Disk is APFS
private bytes, deduplicated by device and inode.

| | Bytes |
| --- | --- |
| Plain Cargo, 32 targets | 53,525,966,848 |
| Tool, pool root and 32 target directories | 40,604,049,408 |
| Difference | 12,921,917,440 = 12.034 GiB |

| Repository | Plain, GiB | Tool, GiB | Saved, GiB |
| --- | --- | --- | --- |
| 1 | 18.608 | 11.404 | 7.204 |
| 2 | 12.656 | 9.711 | 2.944 |
| 4 | 0.593 | 0.407 | 0.186 |
| 5 | 12.106 | 12.656 | -0.550 |
| 6 | 1.560 | 0.748 | 0.812 |
| 7 | 3.992 | 2.359 | 1.633 |
| 8 | 0.335 | 0.531 | -0.196 |

Seven pools, one generation each.

- **20 of the 32 trees failed at least one command in both groups.** 12 trees
  passed both commands in both groups. No tree failed in one group only. Why
  the 20 fail under plain Cargo was not reported.
- Counting only the 12 trees that built, and charging their pools in full to
  the tool: 39,440,109,568 against 26,748,260,352 bytes, 11.820 GiB saved.
- 11 of the tool's 64 invocations fell back, all with "the build failed
  outside local code".
- One tree behaved differently: plain Cargo failed `build` and passed
  `test --no-run`; the tool exited at the lockfile check for both, without a
  report.
- Test subsets equal to plain Cargo in repositories 1, 2 and 4. The check in
  repository 5 hit "No space left on device" on the host volume and the run
  stopped there; repositories 6, 7 and 8 were not checked.
- The tool's own count (`managed_bytes`, allocated blocks) was 48,097,210,368
  bytes, 7.5 GB above the APFS figure for the same files. Not explained.

### What it shows

- **The gate is not decided by this run.** The total is 35 MiB above 12 GiB,
  but most of the trees did not build, so the figure compares partial output
  with partial output. The measurement the gate asks for is of builds that
  succeed.
- **Two repositories took more disk through the tool.** Not explained. A
  fallback after a failed writer builds everything a second time in the
  private directory, which is one candidate.
- **A defect:** with a lockfile that Cargo would have to update, the tool
  exited instead of leaving the command to plain Cargo. Fixed; it is now a
  fallback, and a check covers it.

## 2026-12-09: what the three failing repositories are built for

Reported by the host operator, read-only except for one build. A second run of
the 12 GiB measurement did not start: the volume could not hold both groups.

The 20 trees that failed in the first run, from the plain group's logs:

| Trees | Repository | First error |
| --- | --- | --- |
| 18 | 5 | Local code imports an interface that exists only on Linux |
| 1 | 7 | A build script cannot find a cross C compiler; the workspace sets an Xtensa target, `build-std` and its own toolchain channel |
| 1 | 8 | An embedded dependency declares a section the host object format rejects; the project's script builds for a Thumb target in the release profile |

What the old build directories of repository 5 hold (15 of 18 still exist;
APFS private bytes):

| Directory | Present in | Bytes |
| --- | --- | --- |
| `debug/` | 5 | 30,940,205,056 |
| `release/` | 14 | 13,198,663,680 |
| `aarch64-unknown-linux-musl` | 12 | 11,740,418,048 |
| `riscv64gc-unknown-linux-musl` | 2 | 2,396,983,296 |
| `armv7-unknown-linux-musleabihf` | 1 | 1,052,012,544 |
| `wasm32-unknown-unknown` | 6 | 451,084,288 |

Its scripts pass `--target` and there is a Docker build path. The host has
none of its four Linux targets installed and none of their linkers; one tree
built for one of the targets failed with "can't find crate for `core`".

### What it shows

- **The first 12 GiB run did not measure the real workload.** It built every
  tree for the host in the dev profile. Three of the seven repositories, 20 of
  the 32 directories, are built for other targets, and much of repository 5 in
  the release profile.
- **The tool does not cover that workload.** It pools the dev profile for the
  host only; `--target`, `--release` and a configured `build.target` are not
  shared.
- Whether repository 5's cross builds ran on the host or in a container is
  not established.

A follow-up looked at the five top-level `debug/` directories of repository 5
(30,940,205,056 bytes, of which 4,666,523,648 incremental caches). All five
hold the project's own programs. In one they are macOS arm64 executables
(5,445,308,416 bytes). In the other four they are Linux AArch64 ELF files,
in one case in a build directory with no target subdirectory at all. A
top-level `debug/` with Linux programs is what a build without `--target`
leaves when Cargo itself runs on Linux, so these four were most likely built
inside a Linux container or virtual machine with the directory shared from the
host. The files alone cannot prove it.

## 2026-12-09: a worktree that changes its lockfile broke sharing for the others

Found on Linux while preparing other work, with a new check. Tree A compiles
units of a package version; A then moves to a lockfile without that version;
tree B, which needs those units, could no longer use them: Cargo failed to
write a fingerprint in the sealed pool, in the reader and again in the writer,
and the tool fell back to plain Cargo every time. Results stayed correct.

The cause is the one behind the earlier link defect. Files inside a pooled
unit name other pooled files through the build directory of the worktree that
compiled them. The pool directory of a package was named after its exact
dependency closure, so A's link for that package moved when A's lockfile
changed, and the old paths stopped resolving.

Now a package from a registry whose whole closure is from registries has one
pool directory, named after the package alone; Cargo's unit hash already
tells its versions and dependency choices apart. A worktree's link to it
never moves. Only packages from git, or depending on one, keep a directory
named after the closure, and a worktree gets a separate build directory per
combination of those, so old links stay as they are.

Linux, generated project with registry dependencies: after two trees swap
lockfiles, both read the pool with 154 of 154 external units fresh. The
fixture (git dependencies, with a version change) passes the new check. Not
run on the host. The host's 11 fallbacks in the first 12 GiB run have the
same reason text; whether any had this cause is not known.

## 2026-12-09: other profiles and targets in the pool (Linux)

`--release`, `--profile` and `--target`, and a target set in Cargo's
configuration, are now pooled. A build for another profile or target uses
further directories of the same build directory, each linked into the same
pool directories; Cargo's unit hash keeps the units apart.

Linux, Cargo 1.97 with `RUSTC_BOOTSTRAP=1`. On the fixture: release in two
trees, `wasm32-unknown-unknown` in two trees from the command line and from
the configuration, the dev build for the host untouched, and release units
still usable after the worktree that compiled them is deleted. On the
generated project with registry dependencies, single runs:

| Step | Wall | Role | External fresh |
| --- | --- | --- | --- |
| Tree 0 `run --release`, no release units yet | 40.2 s | writer | 0 of 130 |
| Tree 1 `run --release` | 1.3 s | reader | 130 of 130 |
| Tree 0 `run` and tree 1 `test`, dev | 0.2 s, 0.3 s | reader | all |

The release units added 0.255 GiB to the pool; a plain release target of one
tree is 0.262 GiB. Output equal to plain Cargo. Another target was not tried
on this project. Not run on the host.

## 2026-12-09: the tool inside a Linux container on the host

Reported by the host operator at commit cbcd3d8. Colima 0.10.3 on macOS
(Virtualization.framework, virtiofs), the image repository 5 is built in:
Ubuntu 24.04 on arm64, stable Cargo and rustc 1.100.1 with
`RUSTC_BOOTSTRAP=1`. `acceptance.py` on its own fixture, single runs, times
including container start.

| Run | User | Where the pool and trees are | Passed | Failed | Time |
| --- | --- | --- | --- | --- | --- |
| A | ordinary | the container's own file system | 60 | 0 | 6.8 s |
| B | ordinary | a host directory through virtiofs | 60 | 0 | 16.5 s |
| C | root | the same host directory | 1 | 1 | 1.2 s |

A and B skipped the debugger checks (none installed). In C every invocation
fell back with "root ignores read-only permissions"; the four trees printed
the right values and nothing was shared.

How repository 5 is built day to day, read from its scripts: as root; a new
container per build, removed afterwards; the worktree mounted from the host
with the target directory inside it; Cargo's home inside the image, so
registry downloads of one build are not kept for the next.

### What it shows

- **The mechanism works in a container and on virtiofs** for an ordinary
  user: hard links, locks and read-only permissions behave as on Linux.
- **As repository 5 is built today, nothing would be shared.** The tool
  refuses root, and its protection of the pool rests on file permissions,
  which root ignores.
- A pool on virtiofs made the fixture run 2.4 times slower than on the
  container's file system. One run each; the cause was not separated.

## 2026-12-10: disk on the builds for the host, clean run

Reported by the host operator at commit 6d24836. macOS on arm64, stable Cargo
and rustc 1.98.0 with `RUSTC_BOOTSTRAP=1`, ordinary user. `acceptance.py`: 71
passed, 2 skipped for lack of gdb, none failed.

Repositories 1, 2, 4 and 6 have 10 of the 12 trees that built in the first
run; the other two belong to repositories 7 and 8. Each of the 10 trees ran
`build` and `test --no-run` in the dev profile. Plain group: one empty target
each. Tool group: one pool root, no quota. Both on one APFS volume. APFS
private bytes, deduplicated by device and inode.

| Repository | Trees | Plain, GiB | Tool, GiB | Saved, GiB |
| --- | --- | --- | --- | --- |
| 1 | 3 | 18.600 | 11.404 | 7.195 |
| 2 | 2 | 12.649 | 9.711 | 2.938 |
| 4 | 2 | 0.593 | 0.407 | 0.186 |
| 6 | 3 | 1.560 | 0.748 | 0.813 |
| Total | 10 | 33.402 | 22.270 | 11.132 |

All 40 commands exited 0. No fallback. A test subset in one tree per
repository gave the same result as plain Cargo. In repository 1 the second
and third tree found all 397 external units of `build` and all 398 of
`test --no-run` in the pool.

### What it shows

- **11.132 GiB less on 10 trees, one third of the plain total**, with every
  build succeeding in both groups.
- **Incremental caches are now most of what is left in the largest
  repository:** 9,394,647,040 of repository 1's 11.404 GiB through the tool,
  the same as with plain Cargo. No quota or age limit was set in this run, so
  the tool deleted none.

## 2026-12-10: the repository built inside Linux, two trees through the tool

Same report. Colima, the repository's own image, Linux on arm64, Cargo and
rustc 1.100.1 with `RUSTC_BOOTSTRAP=1`. Changes to the daily start: the
container runs as the host user instead of root, with a writable home; the
pool root and Cargo's home are named volumes owned by that user; the forwarder
is first on `PATH`. A new container per build, as usual. Two trees with
different lockfiles, the project's own release command for a musl target with
two packages selected. Single runs.

| Build | Wall | Role | External fresh | Local fresh |
| --- | --- | --- | --- | --- |
| Plain, tree 1 | 12.6 s | | | |
| Plain, tree 2 | 12.8 s | | | |
| Tool, tree 1 | 14.9 s | writer | 0 of 42 | 0 of 4 |
| Tool, tree 2 | 5.6 s | reader | 42 of 42 | 0 of 4 |
| Tool, tree 1 again, nothing changed | 5.4 s | reader | 42 of 42 | 0 of 4 |
| Tool, tree 2 after one local edit | 6.7 s | reader | 42 of 42 | 0 of 4 |

All builds exited 0, one pool, no fallback, no permission error, no complaint
about the pool and the worktree being on different file systems. The programs
were where the project expects them and behaved like the plain ones in the
checks made (no full boot). Disk, allocated blocks: 183,726,080 bytes for the
two plain targets against 103,292,928 through the tool.

### What it shows

- **The route works for this repository:** an ordinary user in the container,
  the pool on a volume, the real release cross build, units shared across two
  lockfiles.
- **A defect:** the tree that had changed nothing recompiled all its local
  packages. Each container mounts only its own worktree; the tool took the
  other worktree for deleted and emptied its private directory. Fixed: a
  worktree that cannot be found keeps its private directory for a day
  (`--missing-days`), and goes first only under a quota.
- **A second defect:** the two trees only shared a pool after git was told to
  trust the directory and the repository's own git directory was mounted too.
  The tool now reads the repository from the files git leaves in the
  worktree and no longer runs git.
- The project's script passes `--config` in one branch; that still falls back.

Neither fix has been run on the host or in the container.

## 2026-12-10: incremental caches deleted on the host, and the two fixes checked

Reported by the host operator at commit bb14d6a. macOS as before;
`acceptance.py` 72 passed, 2 skipped for lack of gdb, none failed.

The pool root and the 10 trees of the clean run, reused. One build in one
tree with `--incremental-idle-days 0.01`; the other nine trees had been idle
for more than five hours and lost their incremental caches. APFS private
bytes, pool root and target directories deduplicated; the plain figures are
those of the clean run.

| Repository | Plain, GiB | Tool before, GiB | Tool after, GiB | Saved after, GiB |
| --- | --- | --- | --- | --- |
| 1 | 18.600 | 11.404 | 6.492 | 12.108 |
| 2 | 12.649 | 9.711 | 6.759 | 5.890 |
| 4 | 0.593 | 0.407 | 0.320 | 0.273 |
| 6 | 1.560 | 0.840 | 0.521 | 1.039 |
| Total | 33.402 | 22.363 | 14.092 | 19.309 |

What a worktree pays for a deleted cache, one tree of repository 1, single
runs, all 397 external units fresh each time:

| Build | Wall | Local units fresh |
| --- | --- | --- |
| Nothing changed | 1.2 s | 4 of 4 |
| First edit of a leaf function | 34.1 s | 3 of 4 |
| Second edit of the same function | 4.5 s | 3 of 4 |

The repository built inside Linux, same two trees and start as before but
without telling git to trust the directory and without mounting the
repository's git directory, a new pool volume, a new container per build:

| Build | Seconds | Role | External fresh | Local fresh |
| --- | --- | --- | --- | --- |
| Tree 1 | 8.9 | writer | 0 of 42 | 0 of 4 |
| Tree 2 | 5.1 | reader | 42 of 42 | 0 of 4 |
| Tree 1, nothing changed | 0.15 | reader | 42 of 42 | 4 of 4 |
| Tree 2, one local edit | 3.2 | reader | 42 of 42 | 3 of 4 |
| Tree 1, nothing changed | 0.18 | reader | 42 of 42 | 4 of 4 |

One pool throughout, nothing evicted.

### What it shows

- **Sharing alone saves 11.132 GiB on these 10 trees; with the caches of
  idle trees deleted as well, 19.309 GiB,** 58% of the plain total.
- **The price of a deleted cache is one slow build:** 34.1 s for the first
  edit against 4.5 s for the next, about 30 s once per tree that comes back
  into use. An unchanged tree rebuilds nothing.
- **Both container fixes hold:** an unchanged tree stays fresh when trees
  alternate, and the trees find one pool without help from git.
- The one `--config` the project's script passes replaces a registry package
  with a patched copy inside the worktree. That still falls back. Pooling it
  would share little: most packages depend on the replaced one, and its
  location differs per worktree.

## 2026-12-10: the repository built inside Linux, all its trees

Reported by the host operator at commit 91f682d. Colima on macOS, the
repository's own image, Linux on arm64, Cargo and rustc 1.100.1 with
`RUSTC_BOOTSTRAP=1`. Plain group as the project builds daily: root, one empty
target per tree. Tool group: the host user, the forwarder, the pool root and
Cargo's home on named volumes, no quota. A new container per build.

18 trees, 32 commands per group, taken from what each old build directory
holds: 18 release builds for aarch64 musl, 2 for RISC-V, 1 for ARMv7, 6 for
wasm, and 5 dev builds for Linux. The dev commands were reconstructed from
the programs left behind; the original command lines are not recorded.

| | Plain | Tool |
| --- | --- | --- |
| Commands that succeeded | 31 of 32 | 31 of 32 |
| Wall time of all 32 | 720.5 s | 396.2 s |

The one failure is the same compile error in an external package in both
groups. Through the tool: 19 readers, 11 writers, 2 fallbacks, both the
RISC-V command with `--config`. No E0460. Ten invocations printed Cargo's
"Permission denied" or "File exists" before the pool was extended.

Disk for the 17 trees that built completely in both groups, their 30 commands
replayed into an empty pool. Allocated blocks counted inside the container,
deduplicated by device and inode, without Cargo's source cache.

| | Bytes | After deleting idle incremental caches |
| --- | --- | --- |
| Plain, 17 targets | 13,762,740,224 | |
| Tool, pool volume | 6,654,251,008 | 4,978,737,152 |
| of which pools | 2,832,621,568 | 2,832,621,568 |
| of which private directories | 3,821,604,864 | 2,146,091,008 |
| Tool, 17 target directories | 1,093,910,528 | 1,093,910,528 |
| Tool, total | 7,748,161,536 | 6,072,647,680 |
| Saved | 5.602 GiB | 7.162 GiB |

Programs of three trees behaved like the plain ones at their entry points; no
full boot and no hardware.

### What it shows

- **5.602 GiB less on 17 trees through sharing, 41% of the plain total;
  7.162 GiB, 52%, with the caches of idle trees deleted.**
- **The builds took 45% less wall time in total**, single run of each group.
- Together with the 10 trees built on the host: 16.7 GiB through sharing and
  26.5 GiB with the cleanup, on 27 trees. The two measurements count bytes
  differently (APFS private bytes there, allocated blocks here), so the sum
  is approximate.

## 2026-12-10: the trial setup on project A

Same report, macOS, stable 1.98.0. `acceptance.py`: 72 passed, 2 skipped.
A shell without `RUSTC_BOOTSTRAP`, set up as `phase1/TRIAL.md` says.

- `build`, `test --no-run` and `build` again went through the pool without
  fallback; the third found everything fresh in 2.5 s.
- `--version`, `metadata` and `fmt --check` were byte-identical to plain
  Cargo, added no log line and did not receive `RUSTC_BOOTSTRAP`; pooled
  builds did.
- Program output byte-identical to plain Cargo; a test subset 18 passed, 0
  failed in both.
- Plain Cargo removed three unused patch entries from `Cargo.lock`. The tool
  left the file alone: it runs Cargo with `--locked`.
- In the project's workflows one CI step passes `--message-format=json`,
  which falls back, and a release image is built as root, which would too.

A follow-up on Linux, not run on the host: while a build reads the pool,
Cargo's error about the read-only pool is held back and dropped if a writer
then repeats the command, and `--message-format=json` (and its variants) is
handed on instead of falling back.

## 2026-12-14: a newer stable toolchain on the host, and debugger paths

Reported by the host operator at commit bd76867, after the host's stable
toolchain moved from 1.98.0 to 1.100.1. macOS, ordinary user.

- `acceptance.py`: 69 passed, 2 skipped for lack of gdb, 1 failed, 4 not
  run after the failure. The failure: LLDB started elsewhere did not list the
  source of a git dependency with the generated file. Breakpoint and value
  were right.
- Project A with the trial setup and a new pool: `build` writer 0 of 371,
  `test --no-run` writer 330 of 372, no fallback, and no operating system
  error in the output any more.
- `check --message-format=json`: pooled, 658 lines on standard output, all
  JSON, one `build-finished`.

The cause, reproduced on Linux with the same toolchain: Cargo 1.100.1 writes
trimmed paths of dependencies differently. A git dependency is now
`/cargo/git/HASH/REVISION/...` and a registry package
`/cargo/registry/HASH/PACKAGE/...`, where Cargo 1.97 and 1.98 wrote them
relative to the checkout and registry source directories. The generated
debugger files now map both forms. The git hash is the one in the checkout's
directory name; the registry hash is read from a pooled library.

Linux, both Cargo 1.97 and 1.100.1: all 76 checks pass (gdb and LLDB), and
gdb lists a registry dependency's source on the generated project with
1.100.1. Rerun on the host at commit f634668 with 1.100.1: 74 passed, 2
skipped for lack of gdb, none failed.

## The levers, ranked by what has been measured

| Lever | Measured | Scope of the measurement |
| --- | --- | --- |
| Debug info not kept on disk | 38.85% of a build directory | One project |
| One copy per dependency build unit | 19% of all build output | One machine |
| Function-level sharing of dependencies | Candidates of 5.78 GiB in a sample of 14.28 GiB; the saving itself is unknown | 69% of one machine's dependency units |

The benefits can fall on the same artifacts, so they do not add up. The combined
effect has to be measured with everything enabled.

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
code rather than archive files. On a real project the whole library file was
not identical even with incremental compilation off, while 99.80% of the object
bytes were; see measurement 4 on the host.

## Reproduced counterexamples

The three counterexamples from the first review were reproduced by the reviewer
on macOS ARM64 with rustc 1.98.0, and again by the cases in
[acceptance/](../acceptance/README.md) on Linux with cargo 1.97.0.

## First day of the trial with agents: most builds fell back (2026-12-15)

Measured on the host, from the usage log, after the agents' shells were made
to find the forwarder: 21 invocations in 10 worktrees, 16 of them (76.2%)
fallbacks to plain Cargo, 5 as writer, none as reader.

| Reason logged | Count |
| --- | --- |
| `cargo metadata --locked` failed | 11 |
| the build failed outside local code | 5 |

All 11 of the first kind are a lockfile that Cargo had to update: 2 logged
that error, 9 logged the first line of Cargo's output, a warning about a
patch that is not used, which Cargo prints before the same error (reproduced
on Linux with Cargo 1.100.1: a `[patch]` entry no package uses, and a lockfile
without it). About one per worktree: the lockfile in the repository is behind
its manifests, so the first build of every new worktree fell back, the build
that sharing is for.

Changed in the tool: Cargo now updates such a lockfile before the pooled
build, the way the plain command would, unless the command says `--locked` or
`--frozen`; the logged reason is the line that starts with `error`. Checked on
Linux with the acceptance script, 77 of 77 on Cargo 1.97 and 1.100.1. Not yet
checked on the host.

The 5 builds that failed outside local code were in three worktrees; 4 of
them succeeded in the fallback, so plain Cargo built what the pooled build did
not. The log did not hold what Cargo had said. Run again by hand in one of
those worktrees, from a terminal instead of the agent's shell, the same
command succeeded as writer, 174 of 176 units fresh.

A defect found on Linux while adding that text to the log, and assumed, not
shown, to be the cause on the host: when Cargo finds a unit of the pool out of
date, for one because its build script names an environment variable with
`rerun-if-env-changed` and the variable differs, it rebuilds the unit in
place. In a writer's new generation that unit is hard links to sealed files,
the write fails with "Permission denied", and the old unit was kept, so every
later build in that environment fell back as well. An agent's shell and a
terminal differ in their environment, which fits what the host showed.

Changed in the tool: after such a failure the writer builds once more with
only the units Cargo reported as they are, so the others are built anew; and
a fallback of this kind is logged with the lines Cargo printed. Cargo's first
error still appears on the terminal before the second build. Two environments
that take turns on one pool rebuild such units each time, as they would in
one shared target directory. Checked on Linux, 82 of 82 on Cargo 1.97 and
1.100.1. Not yet checked on the host.

## Agents waited for the pool for half an hour and more (2026-12-15)

Reported from the host by the agent that runs the others, not reproduced
there: while the main checkout ran its full checks for about 2.5 hours, three
agents in other worktrees of the same repository waited for 25 minutes and
more, without output, and two builds ran into the agents' time limit. The
agent then turned the tool off for the other agents.

The cause, read from the code and reproduced on Linux: an invocation that
adds to the pool held the pool's writer lock until its Cargo command ended,
and for `cargo test` and `cargo run` that includes the tests and the program.
Every other worktree that lacked one unit waited for that long, silently.

Changed in the tool: a writer only builds (`test --no-run`, `build` for
`run`), publishes, lets go of the lock and then runs the command as a reader.
Waiting for the pool or for the worktree is said on standard error. Checked
on Linux, 83 of 83 on Cargo 1.97 and 1.100.1, with a test that does not end
until another worktree has added to the pool. Not yet checked on the host.

Still so: two commands in one worktree run one after the other, tests
included, where plain Cargo waits only for the build.

Also reported, not explained: in an earlier stress test a test program
"could not be executed". The agent guessed that another worktree replaced
files; nothing measured supports or excludes that yet.

## Two days of daily use by agents (2026-12-17)

Measured on the host by Codex from the usage log, read-only, tool at commit
7f6bd58, Cargo 1.100.1. Counted from the moment that commit was pulled, about
51 hours.

| | |
| --- | --- |
| Invocations | 4,409 in 99 worktrees |
| Reader | 3,346 (75.89%) |
| Writer | 684 (15.51%) |
| Fallback to plain Cargo | 379 (8.60%) |
| External units over the last 7 days | 315,500 used, 49,438 compiled |

The units figure counts a worktree's own repeated builds too, so it is not a
rate of sharing between worktrees.

Fallbacks by what Cargo said first:

| | Count | Cause |
| --- | --- | --- |
| profile is not valid, `trim-paths` is required | 316 | Defect, reproduced on Linux: `cargo clippy` never went through the pool. It hands on to the Cargo it starts only what follows its name, and the tool put its `-Z` flags in front. 283 of these succeeded in the fallback |
| `--message-format=short` | 24 | Not pooled, by design |
| can't skip running doc tests with `--no-run` | 16 | Defect brought in by 7f6bd58: the writer's build-only form of `test --doc` |
| no test target named ..., unexpected argument ... | 23 | Commands Cargo refuses under plain Cargo as well |

Correctness, in a copy of project A in `/tmp` with a new pool: the full test
suite through the tool and under plain Cargo, 1,097 passed, 0 failed and 84
ignored on both sides, the same sets of test names.

Waiting: both messages appeared in the agents' output. One case could be
followed in the log: a `test` in a worktree waited about 10 minutes for a
`build` in the same worktree. The log held one figure for a whole invocation,
so how long invocations waited in all cannot be told from it. The ten longest
invocations were all `cargo test`, up to 16,600 s, nine of them in one
worktree.

Disk: the quota was 40 GiB. What the tool counts against it was 41.327 GiB
while builds were running. `du` showed the pool root at 51 GiB and four
minutes later at 40 GiB, of which the pool itself 0.9 GiB and the private
directories the rest; 6 private directories existed for 99 worktrees used.
Assumed, not shown: the quota is too small for this many worktrees, so
private directories are evicted and rebuilt all the time.

The test program that "could not be executed", before 7f6bd58: Cargo's
message was found, `could not execute process ... (never executed)` for a
test executable after 225 tests in 8 test targets had passed in the same
run. The line with the operating system's error was not kept. Not explained.

Changed in the tool after this report: the flags follow the subcommand, so
clippy is pooled; `test --doc` is built by the writer as it is; the log holds
how long an invocation waited for the pool and for its worktree. Checked on
Linux, 84 of 84 on Cargo 1.97 and 1.100.1. Not yet checked on the host.

## Host check of five fixes, and where the disk went (2026-12-18)

Measured on the host by Codex, tool at commit 01f174b, Cargo 1.100.1.

Acceptance script: 82 passed, 2 skipped for lack of gdb, 0 failed, with the
real Cargo first on `PATH`. Started as first asked, with the forwarder on
`PATH` and `SKIFF_POOL_OFF=1` set, it stopped at the forwarder check after 70
passes: the script handed that variable on to the forwarder it tests. The
script now clears the forwarder's variables and takes the forwarder's
directory off `PATH`; checked on Linux in that arrangement.

On a copy of project A in `/tmp`, new pool:

| Command | Role | External units | Fresh | Seconds |
| --- | --- | --- | --- | --- |
| `cargo build` | writer | 371 | 0 | 46.1 |
| `cargo clippy` | writer | 445 | 180 | 27.0 |
| `cargo clippy` again | reader | 445 | 445 | 1.5 |

Clippy reported the same 242 diagnostics as under plain Cargo. `cargo test
--doc` passed as writer on a small library made for it; project A has no
library, and there the tool extended the pool, built once more and fell back
before plain Cargo gave the same error.

Cargo 1.100 has the per-unit layout without the flag and warns when given
it. The tool now asks Cargo and leaves the flag out; checked on Linux with
1.100.1, where the warning is gone, and with 1.97, which still needs it.

The quota is 80 GiB since this day, by the user's decision.

Disk. The volume went from about 633 GiB used on 2026-12-15 to about 753 GiB
on 2026-12-17, while what the tool manages stayed near its 40 GiB quota. No
snapshot exists to compare with, so what follows is the size of files created
in the last 72 hours that still exist, not a net growth:

| | GiB |
| --- | --- |
| Rust build directories of project C, 26 of them | 50.5 |
| of which `target-linux`, written by builds inside the container | 23.0 |
| System images under a worktree of project D | 28.6 |
| Image and kernel output of project C | 17.7 |

Of 42 Rust build directories in the home directory, 72.1 GiB, the tool knew
1. The others were written by Cargo inside the container, which does not
start the forwarder, by commands with `SKIFF_POOL_OFF=1`, `--manifest-path`
or `--target-dir`, and by the real Cargo called directly. Raising the quota
does nothing about these.

The test program that could not be executed on 2026-12-15: its path was in
the worktree's own target directory, in the per-unit layout that Cargo 1.100
uses by itself; the command, started at 16:19, has no line in the usage log,
and the agents' shells did not find the forwarder until that evening. The
pool root held 2.0 GiB then and no quota was set. So the tool did not run
that command and did not delete anything. The user had cleaned target
directories by hand that afternoon for lack of disk space; that this removed
the test programs is assumed, the times were not compared.

What this showed about the tool all the same, read from the code: the quota
deleted the target directory of an idle worktree without knowing whether a
plain Cargo was at work there. It now leaves a target directory that was
written to within the hour, after the tool's last command in that worktree
ended. Not covered by the acceptance script.

The log now also holds how many things an invocation evicted.

## The fixes of 2df9454 on the host (2026-12-18)

Run by Codex on the Mac with Cargo 1.100.1, the tool at 2df9454, pulled at
Unix time 1797599595.

- Acceptance script, started as it is in the shell that has the forwarder
  first on `PATH`: 82 passed, 2 skipped (no gdb), 0 failed.
- Copy of project A in `/tmp` with a new pool: `cargo build` exit 0,
  `role=writer external=371 fresh=0`; `cargo clippy` exit 0,
  `role=writer external=445 fresh=180`. Neither printed "has been
  stabilized", neither fell back to a private build.
- Default pool, the day before the pull: 351 invocations in 18 worktrees,
  reader 88.3%, writer 8.0%, private 3.7%; 92.50% of the external units were
  not compiled. Waits: twice for the pool, 40.1 s and 24.3 s; once for the
  worktree, 688.5 s.

The report printed the upper of the two middle waits as the median when
their number was even (40.1 s where 32.2 s is right). Corrected.

One agent process still holds the 40 GiB quota in its environment.

## The week of daily use, and five days after it (2026-12-30)

Read by Codex on the Mac from the usage log and the pool, Cargo 1.100.1.
W is the week from the pull of 2df9454 (Unix time 1797599595, seven days);
X is the five days after it. 7ab8cc9, pulled at the start of X, changed the
report only.

| | W | X |
| --- | --- | --- |
| Invocations | 1,992 | 71 |
| Worktrees | 72 | 15 |
| reader | 91.57% | 63.38% |
| writer | 5.52% | 33.80% |
| private (fallback) | 2.91% | 2.82% |
| External units not compiled | 94.30% | 67.41% |
| Waits for the pool: number, longest | 3, 46.2 s | 3, 5.0 s |
| Waits for the worktree: number, longest | 16, 752.5 s | 6, 46.1 s |
| Invocations that evicted, things evicted | 91, 197 | 3, 8 |

None of the 15 worktrees of X was seen in W, and four of its seven pools
were new. That this explains the lower reuse in X is assumed; the tool's
build logic did not change between the two.

The 60 fallbacks:

- 41: `--message-format=short`, which the tool did not pool.
- 5: the tool added `--locked` to a command that had it already, and Cargo
  refuses an argument given twice. Reproduced on Linux with Cargo 1.97 and
  1.100.1. The private build that followed succeeded.
- 14: wrong arguments or a test target that does not exist; they failed in
  the private build too.

Both tool causes are removed: `--locked` is added only where the command has
neither it nor `--frozen`, and `--message-format=short` and `human` are
pooled, the short form rendered by Cargo into its JSON messages. The
acceptance script has 86 checks now: 86 of 86 on Linux with Cargo 1.97; on
1.100.1 all pass but the ones skipped as before. Not yet run on the host.

One wait was longer than five minutes: 752 s for the worktree, a `test`
behind another command in the same worktree. Known limit.

Eviction: of the first invocations of each worktree in the 24 hours after
an eviction, 62 in W could be compared with at least three earlier runs of
the same command; one, a `clippy`, compiled 112 external units where it
usually compiled none and took 12.7 s longer. The log does not say which
units were evicted, so cause is not shown.

Correctness, copy of project A in `/tmp`, new pool, `cargo test
--no-fail-fast`: 1,097 passed, 0 failed, 84 ignored with a cold pool
(writer), with the warm pool (reader, 372 of 372 external units reused) and
with plain Cargo; same test names. The default pool was not used for this:
a run through it writes there, which the task forbade. An earlier
comparison is said to have met an error loading a dynamic library on the
toolchain the project pins (1.91.1); its report has not been seen here and
it is not known whether the tool had a part in it.

Switched off: in X, 32 shell commands of agents set `SKIFF_POOL_OFF=1`, in
release and cross-platform build scripts; how many Cargo builds that was,
and why, is not known. In W one direct call of the real Cargo was found.

### Where the private directories' space is

Pool root 68.2 GiB: pools 8.6 GiB, private 59.6 GiB; managed total 71.9 GiB
under the 80 GiB quota. Of the private space 92.8% is local build output,
and two worktrees hold 86% of it.

An assumption made on 2026-12-23 from reading the code is overturned: that
a busy worktree collects old views (one per lockfile and kind of build) that
nothing evicts. Both large worktrees have exactly one view. They are large
in themselves:

- The largest, 41.5 GiB, the main checkout of project B: 723 integration
  test programs (355 test sources, each built for debug, 74.7 MiB on
  average, and for release, 22.6 MiB), 34.0 GiB; with their object files
  37.1 GiB, 89% of the worktree. Files with equal content: 12 MiB. Equal
  64 KiB blocks among the test programs: 0.35%.
- The second, 9.2 GiB: spread over test programs, object files and
  libraries.

Plain Cargo writes the same programs into the worktree's target directory;
the tool neither adds to this nor takes from it. Nothing was deleted to
check what could be recovered.
