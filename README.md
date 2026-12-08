# Skiff

A Rust build engine designed around four goals: **many, fast, good, frugal** (多快好省).

> **Status: design stage.** There is no build engine in this repository yet.
> It holds the design, its first review, runnable acceptance cases, and a
> measurement tool. Every performance figure in the design is a target, not a
> measurement.

A skiff is a small, light boat. The name says what the project is after.

## The problem

Rust builds are slow and use a lot of disk, and it gets worse with every project
you add to a machine:

- The same code is analysed three times, by rust-analyzer, `cargo check` and
  `cargo build`, and none of them reuses the others' work.
- Every project and every worktree keeps its own `target` directory with its own
  copy of every dependency.
- Concurrent builds each try to use every CPU core.

## The idea

Three rules, from which the rest of the [design](docs/design.md) follows:

1. **All state lives in one store.** A content-addressed, immutable store shared
   by every project and worktree on the machine. Processes own nothing and can be
   killed at any time.
2. **All work is triggered by a demand.** Run a test, answer an editor query,
   serve a debugger. The semantic check covers everything and is shared
   machine-wide. Machine code is generated only for what a demand can reach.
3. **Resources are budgets handed out by one scheduler.** CPU, memory and disk
   are managed per machine, not per project.

| Goal | Meaning |
| --- | --- |
| Many | Many projects and worktrees on one machine at once. A new one costs only what is unique to it. |
| Fast | Time from saving a change to seeing its result. |
| Good | Simple architecture, the same accept/reject results as rustc, no configuration changes. |
| Frugal | Hard machine-wide limits on disk and memory. |

Skiff is not a new language and does not replace Cargo's dependency resolution.
The plan is to reuse the libraries rustc and rust-analyzer already share, a
single-pass back end for development builds, LLVM for release builds, and rustc
itself as the referee for correctness.

## What the first measurement says

One developer machine was scanned on 2026-12-08: 53 Cargo build directories,
189.48 GiB of build output.

- **Most dependency compilations were repeats.** The machine held 21,877 copies
  of dependency artifacts for 9,051 distinct build units. 58.6% of the copies
  duplicate a build unit that already exists elsewhere on the machine.
- **Sharing addresses about a third of the disk at most.** Dependency libraries
  are 36% of the output. One copy per build unit would save 19% of all build
  output. One copy per package, an upper bound, would save 32%.
- **More than half of the disk derives from the workspaces' own code**:
  incremental caches, executables and test binaries, and loose object files.
  Sharing identical files does not touch it.
- **The same version is usually not the same build.** 82.7% of dependency
  records also appear in another repository's lockfile, yet one package version
  exists as 5.79 build units on average.

- **Debug info is the largest disk lever measured.** Turning it off shrank the
  build directory of one large project by 38.85%.
- **Function-level sharing of dependencies is a small disk lever.** Half of the
  extra build units come from different build profiles, and only 6% from
  different feature sets.

- **Cargo's shared build directory already delivers most of the sharing.** Across
  two repositories and two extra worktrees it compiled 60% fewer dependency
  units and took 52.6% less time.
- **Sharing a build directory between trees with different source is unsafe.**
  Four worktrees with different edits all built successfully and then ran one
  another's program. Only external dependencies are safe to share this way.
- **An edit takes more than 5 s to show its result today.** Linking is 6% of it.
  Most of it is the compiler rebuilding one whole downstream crate, plus 0.9 s that macOS spends on the first run of a newly linked binary. The second part depends on which application starts the binary and is a few milliseconds from Terminal; the first has no existing fix.

Phase 1 therefore shares external dependencies from one read-only pool instead of writing its own store. The design says which parts are measured and which are assumed. It is accepted when it removes at least 12 GiB from this workload
with debugging intact. Details and caveats are in [docs/measurements.md](docs/measurements.md).

## What is in this repository

| Path | What it is |
| --- | --- |
| [docs/design.md](docs/design.md) | The design: store, front end, back end, scheduler, verification, roadmap |
| [docs/review-01.md](docs/review-01.md) | The first review and how the design answered each point |
| [docs/measurements.md](docs/measurements.md) | What has actually been measured so far |
| [acceptance/](acceptance/README.md) | Counterexamples from the review as runnable cases, with a runner |
| [tools/skiff_scan.py](tools/skiff_scan.py) | Read-only scan of duplicated build output on your machine |
| [crates/skiff-cli](crates/skiff-cli) | Placeholder for the `skiff` command. It builds nothing yet and says so. |

## Try it

Measure the duplication on your own machine. The script only reads; it never
modifies or deletes anything.

```
python3 tools/skiff_scan.py ~/code
```

Run the acceptance cases against the reference toolchain:

```
python3 acceptance/run.py --mode clean
python3 acceptance/run.py --mode cached
```

## Roadmap

Progress is decided by gates, not dates. Each phase has a gate that must pass
before the next one starts; see the [roadmap in the design](docs/design.md#roadmap).

| Phase | Content |
| --- | --- |
| 0 | Validate the assumptions by measurement |
| 1 | Sharing on the official toolchain: one read-only pool of external dependencies with a private build directory per tree, plus quota, path remapping and a debug info policy |
| 2 | Front end: the query system, pinned to one rustc version |
| 3 | Development back end: single pass, shared object files, image patching |
| 4 | Release builds |

## How to help

At this stage the most useful contributions are evidence and objections:

- Run `tools/skiff_scan.py` and share the numbers (see [CONTRIBUTING.md](CONTRIBUTING.md) for what to redact).
- Find a counterexample to the design and turn it into an acceptance case.
- Review the design. The first review changed it in eight places.

## Relationship to the Rust project

Skiff is an independent project. It is not affiliated with or endorsed by the
Rust Project or the Rust Foundation. It depends on their work throughout, and
the official toolchain remains the reference for what a correct build is.

## License

Licensed under either of

- Apache License, Version 2.0 ([LICENSE-APACHE](LICENSE-APACHE))
- MIT license ([LICENSE-MIT](LICENSE-MIT))

at your option.

Unless you explicitly state otherwise, any contribution intentionally submitted
for inclusion in this project by you, as defined in the Apache-2.0 license,
shall be dual licensed as above, without any additional terms or conditions.
