# Skiff design

**Status: phase 1 in progress.** The phase 1 tool exists in `phase1/` and is
being measured; the later phases are design only, and every performance figure
for them is a target. What has been measured is in
[measurements.md](measurements.md). Terms are defined in
[GLOSSARY.md](../GLOSSARY.md), decisions and their reasons in [adr/](adr/).

Skiff is a design for a Rust build engine. One engine replaces the three front
ends that run side by side during development, and every project on the machine
shares one content-addressed store. The aim is that build time and resource use
depend on what changed and on the code actually used, not on the total size of
the project and its dependencies.

## Goals: many, fast, good, frugal (多快好省)

| Goal | Meaning | Design target (not measured) |
| --- | --- | --- |
| Many | Develop and build many projects on one machine at the same time | Adding a project or a worktree costs only the code that is unique to it |
| Fast | Time from saving a change to seeing its result | After editing a leaf function, 0.2 s at p95 from save to the first output of the new value, with compiling, linking and program start all counted. Two cases are reported separately: the first run of a newly produced binary, and a rerun of the same binary. Today's toolchain measured 5 s or more on one project. |
| Good | Simple architecture, correct results, usable without configuration | Accepts and rejects the same programs as rustc, with the same test results; existing projects need no changes |
| Frugal | Low memory, disk and CPU use | Machine-wide hard limits for disk and memory. Phase 1 acceptance: on the measured workload of 53 build directories, at least 12 GiB less disk with debugging intact. A target for the later phases is not set yet. |

### Problems today

- The same code is analysed three times. rust-analyzer, `cargo check` and
  `cargo build` each do the work and reuse nothing from one another.
- Every public non-generic function of every dependency is compiled. The linker
  discards what was not needed.
- Every project and every worktree has its own `target` directory. The same
  dependency is stored many times, and old artifacts are never cleaned up.
- Debug info and statically linked test executables take a large share of the disk.
- Concurrent builds each try to use every CPU core and slow one another down.

### Non-goals

- Changing the semantics of the Rust language.
- Replacing Cargo's dependency resolution, registries or lockfile.
- Producing better optimised code than LLVM. Release builds keep using LLVM.
- Embedded and WebAssembly targets, in the first phases.

## What is measured and what is assumed

Sharing external dependencies and the debug info policy are supported by
measurement. The purpose-built store, the global scheduler and the new front end
are assumptions. The sections below are written along that line. The numbers are
in [measurements.md](measurements.md).

| Design point | Status | Evidence |
| --- | --- | --- |
| Sharing external dependencies | Supported | A shared pool compiled 60% fewer dependency units; four worktrees reading one warm pool built in 7.1 s, all correct |
| Deduplicating by object member | Supported | Object files of same-named libraries were identical in 26 of 26 pairs; 99.80% of local object bytes were identical after path remapping |
| Dependencies without debug info, rebuilt on demand | Supported, at a cost | Build directory 26.8% smaller; 37 s before the first debugging session; superseded artifacts must be evicted; in the pool tool on one generated project, 58% less disk and 9.8 s to restore three dependencies |
| Sharing local code | Wrong when keyed by build-unit identity | Four worktrees ran one another's program; needs keying by source content |
| Global scheduler | Premise not confirmed | Two concurrent builds used 7.87 of 24 cores |
| Function-level sharing of dependencies, for disk | Small | Candidate artifacts were 5.78 GiB |
| Caching type checking per function | Not where the time is | Type checking took 0.16 s of a 5.6 s edit cycle |
| Not rebuilding a downstream crate after an upstream body edit | Assumption, with supporting evidence; the one gap with no existing tool | Moving the edited function into a small crate still rebuilt the whole test crate; the nightly has no switch for Relink Don't Rebuild |
| First-run cost of a new binary on macOS | Depends on the launching host; reported separately, not counted as compile time | About 0.9 s when started by the coding agent's host application, a few milliseconds from Terminal; the cause is not established |
| A new front end that agrees with rustc | Assumption, highest risk | The first review reproduced three counterexamples |
| 0.2 s from save to result | Target | Today 5 s or more |

## Three rules

The whole design follows from three rules. They describe the final form. Phase 1 implements only the parts that measurement supports.

1. **All state lives in the store.** Every analysis result and artifact is kept
   in one content-addressed, immutable, machine-wide store. Processes own no
   state and can be killed and restarted at any time.
2. **All work is triggered by a demand.** There is no "build the whole project"
   action. There are demands: run a test, answer an editor query, serve a
   debugger request. The semantic check covers all code in the current
   configuration and its results are shared machine-wide. Machine code is
   generated only for the code a demand can reach.
3. **Resources are budgets handed out by a scheduler.** CPU, memory and disk are
   machine-wide budgets. One scheduler per machine assigns them to the tasks of
   all projects.

Three consequences:

- Editor support, checking, compiling and debug info are different queries on the
  same dependency graph. Analysis happens once.
- Dependency code that is never used gets no machine code. Its semantic check
  happens once per machine.
- Adding a project adds only the work and storage that are unique to it.

## Architecture

The diagram shows the final form. Phase 1 builds only the sharing of external
dependencies; the scheduler and the purpose-built store in it are assumptions.

```mermaid
flowchart TB
    cli["Command line<br/>cargo-compatible commands"]
    editor["Editor<br/>language server protocol"]
    debugger["Debugger<br/>symbols on demand"]
    tests["Tests<br/>only the affected ones"]
    sched["Scheduler (one per machine)<br/>global queue, priorities, CPU and memory budgets, single flight"]
    subgraph workers["Workers (several per project, disposable)"]
        fe["Front end<br/>on-demand queries, per function<br/>check everything, generate on demand"]
        be["Back end<br/>development: single pass<br/>release: LLVM"]
        art["Artifacts<br/>image patching<br/>shared object files"]
        ex["Executors<br/>proc-macro sandbox<br/>traced build scripts"]
    end
    store[("Store (the only state on the machine)<br/>analysis results, machine code, build-script output, test results<br/>content-addressed, immutable, memory-mapped, disk quota")]
    official["Official toolchain<br/>reference, full diagnostics, fallback"]
    cli --> sched
    editor --> sched
    debugger --> sched
    tests --> sched
    sched -->|dispatch| workers
    workers <-->|read and write| store
    workers -.->|fallback and comparison| official
```

Demands enter through four kinds of client. The scheduler hands tasks to workers
by priority and budget. Workers read existing results from the store and write
new ones back. When a worker meets something Skiff does not support, it passes
the request to the official toolchain.

## Sharing and the store

Sharing comes in two steps. Sharing external dependencies on the official
toolchain is supported by measurement. The purpose-built content-addressed store
is a later assumption.

### What measurement supports

- **External dependencies can be shared safely.** Two repositories and two extra
  worktrees sharing a build directory compiled 60.36% fewer dependency units.
  An independent repository hit 41.80%, an extra worktree at the same commit
  100%. It works on the stable toolchain.
- **Local packages cannot be shared by build-unit identity.** A local package has
  the same identity in every worktree. With different source the artifacts
  overwrite one another, and a successful build runs another tree's program.
- **Deduplication belongs at the level of object members.** Libraries with the
  same name and different bytes had identical object files and differed only in
  metadata. Comparing whole libraries misses nearly all of the opportunity.
- **Reusing a whole library requires its metadata identity.** Swapping same-named
  libraries fails with E0460.
- **Paths must be remapped consistently.** Paths of the build directory enter the
  metadata and propagate to dependents. With one mapping, whole dependency
  libraries were byte-identical.
- **A quota with eviction is required.** Existing tools never clean up, and
  restoring debug info on demand keeps two sets of artifacts.

### Phase 1

1. External dependencies live in a read-only pool, one per repository and
   toolchain, shared by all worktrees of that repository whatever their
   lockfiles. Each tree has a
   private build directory for its local packages and incremental state. In the
   prototype measured, four worktrees built concurrently in 7.1 s without an
   outer lock, each printed its own value, and every dependency unit was a hit.
2. All builds use the same path remapping.
3. Disk has a hard quota. The least recently used artifacts are evicted. Any
   artifact can be rebuilt, so eviction affects speed only.
4. Dependencies are built without debug info. Debugging rebuilds the packages
   involved, and the superseded set is evicted.

Cargo has no public setting that separates the build directory for local and
external packages, so phase 1 provides that separation itself. A cold pool was measured too: one writer builds the pool and publishes it
atomically while the other trees wait and then read concurrently. Four worktrees
starting from an empty pool finished in 54.8 s, every external unit was compiled
once, each tree printed its own value, and no half-written entry was observed.
The phase 1 tool was then run on the host and on Linux: extending the pool
rebuilt no local code in the other worktrees, and a writer killed in mid-build
left the pool usable. Not tested: power loss.

### Assumption: a purpose-built content-addressed store

What follows is the final form. None of it has been verified. Measurement shows
it does little for dependency disk space, so whether it is worth building depends
on whether it shortens the edit cycle.

- **Content addressing.** The key of an object is the hash of all its inputs, and
  an object is never modified once written. The granularity is the function, not
  the crate. Local code is keyed by source content, which is what makes sharing
  between worktrees safe.
- **Reuse decided from recorded query inputs.** A result is reused only if every
  input its query read is unchanged. An `impl` inside a function body is an item.
  "There was no other candidate" is an input. Type checking and code generation
  are cached separately. In release builds, optimisation facts about a callee
  that was not inlined are inputs.
- **Lock-free and crash-safe.** Objects are written to a temporary file and
  renamed atomically. A project's state is a root pointer switched atomically. A
  process can be killed at any time. This is what removes the serial lock of a
  shared build directory.
- **Memory mapping.** Objects are read without deserialisation, and processes
  that map the same file share physical memory.
- **Incremental correctness.** Queries are pure and read inputs only through
  recorded interfaces. Equal inputs give byte-identical output. Idle time is
  used to recompute random cache entries and compare.

## Front end

The front end is a demand-driven query system that serves the editor, checking
and compilation at once.

### One engine for editor, check and build

Completion and navigation in the editor, checking on save and compiling before a
run all read the same analysis results. Dependencies are tracked per function. A
crate is a namespace, not a unit of compilation.

### Check everything, generate on demand

The semantic check covers all code in the current configuration. Machine code is
generated only for reachable code.

- **Finish the full check before reporting success.** Before a build reports
  success or starts the program, the engine must hold the complete semantic check
  for the current configuration, including dependency functions that are never called.
- **Share check results machine-wide.** Results are cached per function. A check
  that one project completed, and that is still valid, is reused by every other
  project. Each machine checks a given dependency once.
- **Generate machine code by reachability.** Besides direct calls, reachability
  covers function pointers, vtables, drop glue, exported symbols and
  link-section registrations.
- **The editor may get partial results early.** Completion, navigation and
  errors in the current file do not wait for the full check.
- **Expand every macro.** Each referenced crate is parsed in full and all its
  macros are expanded, including those inside function bodies, because they can
  expand to an `impl`.

The Rust project's [Fast Builds roadmap](https://goals.rust-lang.org/2026/roadmap-fast-builds.html)
lists "crate slicing", compiling only the parts of a crate that are needed, as a
future direction and cites experiments showing build-time improvements of 1.4x
to 30x. That figure is the roadmap's, not a Skiff measurement, and it
corresponds to the "generate on demand" half only.

### Reusing the semantic core

Trait solving, type layout, pattern exhaustiveness and lexing use the libraries
that rustc and rust-analyzer already share. Eight of them are published on
crates.io under the `ra-ap-rustc_*` prefix; see the
[rustc dev guide](https://rustc-dev-guide.rust-lang.org/solve/sharing-crates-with-rust-analyzer.html).

Type layout must match rustc bit for bit, because the result of `size_of` feeds
back into the type system. A different layout would change what type-checks.

These libraries cover algorithms. The full chain from name resolution and type
inference to MIR construction and borrow checking has to be written for Skiff,
and it is the part that is hardest to keep aligned with rustc. A front end that
emits one lifetime constraint too few can accept a wrong program even when it
calls the same solver.

### Pinning a rustc version

The first phases align with one fixed rustc version. Cases that must pass and
cases that must be rejected are both verified, and the supported scope is stated
from those results. Following new versions comes after that.

### Narrowing rechecks when impls change

- Impls are indexed by trait and receiver type. Blanket impls are tracked separately.
- Every method lookup and trait solve records the index entries it read,
  including "no candidate".
- When an impl is added or removed, only queries that read a related index entry
  are redone. If the result of a solve is unchanged, nothing propagates to callers.
- A widely applicable blanket impl can still cause a large recheck.

### The standard library

The standard library is compiled from source once and stored for the whole
machine. rustc's precompiled standard library uses an internal format with no
stability guarantee, so the engine cannot read it. The long-term risk this
creates is listed under risks.

### Diagnostics

The engine shows its own diagnostic immediately, then runs rustc in the
background and replaces it with rustc's full diagnostic. A large share of builds
during development end in an error, so the speed and quality of the error path
matter as much as those of the success path.

## Back end and artifacts

Development builds and release builds share the front end and differ in the back end.

### Development builds

- **Single-pass back end.** Machine code is generated directly from the
  intermediate representation, without LLVM. The candidate is the TPDE framework.
  Its [paper](https://arxiv.org/abs/2505.22610) reports compiling 8x to 24x
  faster than LLVM -O0 on SPECint 2017 with comparable run-time performance, for
  x86-64 and AArch64.
- **Minimal inlining.** Only tiny functions are inlined. This buys test run-time
  speed for almost no compile time.
- **Patch, then restart.** Every function has its own slot in the image. After a
  change the engine produces a complete, consistent new image, updating machine
  code, relocations, unwind and cleanup tables, line tables and the build ID
  together, and publishes it atomically for the next launch. The first versions
  do not modify a running process.
- **Shared object files.** The object files of dependencies are stored once per
  machine. Each program takes the same object files from the store and links its
  executable from its own link manifest, with the same link behaviour as the
  official toolchain.
- **Shared dynamic image (optional).** Targets whose behaviour is known not to
  change can go further and share one dynamic image, with tests and executables
  as thin shells that refer to it. Programs that locate resources relative to
  their own module, and libraries that rely on the linker to collect
  registrations (such as `linkme`), can behave differently under dynamic linking
  and do not use it.
- **Standard artifacts.** The output is a standard native executable. Inline
  assembly, SIMD and profilers work with their usual semantics.

Two measured facts shape how artifacts are shared. First, libraries with the
same build-unit name often differ only in metadata, because paths of the build
directory are recorded in it and propagate to dependents through crate hashes,
while their object files are byte-identical. Second, swapping such libraries
fails with E0460. Object members are therefore deduplicated by content, and a
whole library is reused only together with the metadata identity its downstream
was built against. With paths remapped, 99.80% of the object bytes of local code
were identical between two worktrees.

### Release builds

- The back end is LLVM. Only reachable code is given to it.
- Optimised machine code is cached per function cluster. A cluster is a function
  plus every function inlined into it. A change re-optimises only the clusters
  that contain it. If a callee that was not inlined supplied optimisation facts
  to the caller, those facts are part of the cluster's inputs.
- During the transition, release builds are done by the official toolchain. See
  correctness and verification.

### Later optimisation

Generic instances with the same layout, such as `Vec<u32>` and `Vec<i32>`, can
be merged before machine code is generated. The gain is compile time and binary
size at no run-time cost. The normalisation rules are intricate and an easy
source of subtle bugs, so this waits until the core is stable.

## Debug info on demand

Executables carry no full debug info. The engine generates it when a debugger asks.

- An executable contains a build ID and line tables. Line tables serve panic backtraces.
- The engine runs a local symbol service. On Linux it speaks the debuginfod
  protocol: the debugger sends the program's build ID and receives the matching
  debug symbols on demand; see
  [Ubuntu's description](https://ubuntu.com/server/docs/how-to/debugging/about-debuginfod/).
  On Windows it speaks the symbol server protocol.
- On a request, the engine generates symbols from the analysis results in the
  store, and only the part that was requested.
- Most builds are never debugged. Those builds pay neither time nor disk for debug info.

### A phase 1 variant

Debug info is the largest disk lever measured so far: turning it off shrank the
build directory of one large project by 38.85%. Generating symbols on demand
needs Skiff's own back end and belongs to phase 3. A cruder form may be possible
in phase 1 on the official toolchain: build dependencies without debug info by
default, and rebuild the packages involved with debug info when the user starts
debugging. The cost is a rebuild before the first debugging session. Measured on one project of 303 packages: with debug info for local packages
only, the build directory was 26.8% smaller than with full debug info.
Restoring debug info for three dependencies rebuilt 46 packages in 37 s, and
breakpoints, variables and backtraces then worked in the debugger. Keeping both
sets of artifacts made the directory larger than a full-debug build, so the
superseded set has to be evicted. The phase 1 acceptance figure does not depend
on this variant.

### Old builds

After a new image is published, the symbols of the old image remain available by
its build ID until they are evicted, so crash reports from an older build can
still be symbolised. The corresponding mechanism on macOS is not yet confirmed
and is listed as an open question.

## Macros, build scripts and C dependencies

All three are "run an arbitrary program and take its output". They are cached by
input in the same way.

### Procedural macros

- They run in a deterministic sandbox (WebAssembly). Equal input gives equal
  output, and expansions are cached by input.
- A macro that needs to read a file or an environment variable does so through a
  controlled sandbox interface. What it read becomes part of the cache key.
- A macro that needs the network or a database, such as one that validates SQL
  at compile time, runs natively and is not cached.

### Build scripts

- A build script is compiled by the development back end and run natively. The
  engine traces the files and environment variables it actually reads and uses
  them as the cache key.
- Its output, generated code and compiled static libraries alike, goes into the
  machine-wide store and is shared across projects.
- Many build scripts probe compiler features by invoking rustc. The engine
  provides a rustc-compatible command-line entry point to answer those probes.

### C dependencies

The C code in crates such as `ring` and `zstd-sys` is compiled by the system C
compiler. The engine does not speed up C compilation. It only guarantees that
the same input is compiled once per machine. C object files go into the store
and are linked from each program's manifest like any other object file.

## Many projects

The main waste with many projects on one machine is repeated compilation, and
measurement supports that. The CPU contention a global scheduler would solve did
not appear on the machine measured.

### What measurement supports

- **Repeated compilation is the largest waste.** 58.6% of dependency artifacts on
  disk were extra copies of an existing build unit.
- **Worktrees of one repository are the largest opportunity.** 72% of the
  duplication across build directories was inside one repository. An extra
  worktree at the same commit hit every dependency unit and built in 0.2 s
  instead of 34 s. Several AI agents working in parallel, each in its own
  worktree, is exactly this situation.
- **Concurrent builds did not saturate the CPU.** Two projects built at once used
  7.87 of 24 cores and finished 1.52 times faster than in sequence.
- **Concurrency slows each response.** With four worktrees edited at once, the
  p50 from save to result rose from 5.2 s to 6.5 s.
- **Builds sharing one build directory run one at a time.** One compiles while
  the others wait for the lock. A read-only pool with private build directories
  does not have this problem.

### Sharing local code between worktrees

By default the artifacts of the same local source in two worktrees differ,
because they embed each worktree's absolute path. With paths remapped, 99.80% of
the local object bytes were identical.

Local code can therefore be shared between worktrees on two conditions: no
absolute paths in the artifacts, and keys derived from source content instead of
build-unit identity. Cargo does not offer the second, so this comes after phase 1.

### Assumption: a global scheduler

The scheduler is one lightweight process per machine that assigns CPU and memory
to the tasks of all projects by priority and budget. Its premise is that
concurrent builds fill the CPU. That did not happen on the 24-core machine
measured. Its value has to be measured on smaller machines and with more
concurrent builds before it is built.

| Priority | Task | Constraint |
| --- | --- | --- |
| 1 | A request the user is waiting for (run, test) | Runs immediately |
| 2 | Editor queries | Run immediately |
| 3 | Background full check of the workspace | Uses only what the budget leaves over |
| 4 | Idle spot-checks of the cache | Leftover budget only; paused on battery |

- **Single flight.** When two tasks need the same object it is computed once,
  without making whole builds wait as a shared build directory does.
- **Machine-wide memory budget.** The budget decides how many workers run. Shared
  objects are memory-mapped and take physical memory once.
- **Recoverable.** The scheduler holds no state that cannot be recovered.

### Limits

Projects on different toolchain versions or target platforms share less. In the
sample measured, half of the extra build units came from different profiles and
a fifth from different toolchain versions.

### Relation to Cargo's plan

Cargo's [cross-workspace cache goal](https://goals.rust-lang.org/2026/cargo-cross-workspace-cache.html)
plans an automatic cross-workspace artifact cache. As of 2026-12-08 the nightly
had no switch for it. When it becomes available it should be measured and
preferred over anything Skiff provides for the same purpose.

## Tests

After each change only the affected tests are rerun, because in large projects
running tests often takes longer than compiling.

- The engine records the set of functions each test can reach. After a function
  changes, only tests whose set contains it need to run again.
- Unaffected tests reuse their previous result, and the report says so.
- A test that reads files, environment variables, the network or the clock has
  inputs outside the dependency graph. It runs every time by default.
- Doc tests are treated like other tests: extra roots, code generated by
  reachability, sharing the object files in the store.
- A full run is always available and is the default in CI.

## Correctness and verification

Skiff is another implementation of Rust. Its agreement with rustc is established
by continuous comparison. Today there is a verification plan and no proof.

### rustc as the referee

- On the few thousand most downloaded crates on crates.io, two results are
  compared automatically: whether the crate is accepted, and whether its tests
  pass. Any difference is an engine bug.
- rustc's own test suite, with tens of thousands of cases and expected outcomes,
  is a second exam.
- The first phases pin one rustc version and compare both cases that must pass
  and cases that must be rejected. After alignment, Skiff follows nightly daily:
  nightly is 6 to 12 weeks ahead of stable, which is the time available for fixes.

### Reproduced counterexamples

The first review reproduced three counterexamples on macOS ARM64 with rustc
1.98.0. They are acceptance cases in this repository
([acceptance/](../acceptance/README.md)) and were reproduced again there on
Linux with cargo 1.97.0.

| No. | What is done | What rustc does | What the design must do |
| --- | --- | --- | --- |
| 1 | Add `impl B for S {}` inside the body of a function that is never called. No signature changes. | `S.tag()` in another function, legal before, fails with E0034 because there are now two candidate methods. | Decide reuse from the inputs each query read. Treat items inside function bodies as items. |
| 2 | The application calls only `ok()` of a dependency. A private, never-called function in the dependency is changed to return the wrong type. | `cargo run` fails with E0308. The program does not start. | Finish the full semantic check before reporting success or starting the program. |
| 3 | Link one C object file statically and dynamically, and ask `dladdr` which image an internal static variable belongs to. | Static linking reports the main program. Dynamic linking reports the shared library. | Link from each program's own manifest by default. Use a dynamic image only for targets whose behaviour is unchanged. |

A fourth case came from measurement, not from the review: four source trees of
one package, each returning a different value, built with one shared build
directory. Every build succeeds and the trees can run each other's program.
Any sharing scheme must make each tree run its own value. Acceptance case 04.

### The minimal experiment

The riskiest goal is the part of "good" that says build results match rustc. Two
packages are enough to test it.

1. Turn counterexamples 1 and 2 into cases.
2. Build the legal version A, the broken version B, and the restored version A, in that order.
3. At each step compare three things: clean rustc, clean Skiff, and Skiff reusing the cache from the previous step.
4. Check the exit status, whether the program started, and its output.

A failure of clean Skiff means the front end is wrong. A failure only of cached
Skiff means a stale cache entry was used. `acceptance/run.py` implements the
reference side of this experiment.

### Acceptance case for image patching

Make a function outgrow its slot, add a local variable with a `Drop`
implementation, and trigger a panic. Check three things: the destructor runs
exactly once, the line numbers in the backtrace and at breakpoints are right,
and crash reports from the old build still find the old symbols.

### Transition

- Development builds use Skiff. Release builds and CI use the official
  toolchain. Shipped binaries are not affected by Skiff bugs.
- The same tests run on both paths. A different result is a bug.
- Release builds move to Skiff when the comparison pass rate reaches a threshold
  that is still to be set.

### Whole-request fallback

When Skiff meets an unsupported target, an unsupported language feature or an
internal error, it completes the request with the official toolchain and says
why. The user is never stuck.

### Explaining rebuilds

Every recomputation can give its chain of causes, for example: function A was
rebuilt because the layout of type T changed, because the type of field f was
edited. The dependency graph already records these relations, so printing them
costs nothing extra.

## Compatibility and scope

Existing projects work without any configuration change, and leaving is always possible.

### Promises

- **Semantics.** The full semantic check for the current configuration finishes
  before a build reports success or starts the program. Programs are accepted
  and rejected as rustc accepts and rejects them.
- **Linking.** By default each executable is linked from the program's own link
  manifest, with the behaviour of the official toolchain.
- **Command line.** Cargo's commands and arguments (`build`, `run`, `test`, `check`).
- **Configuration.** The existing `Cargo.toml`, `Cargo.lock` and
  `.cargo/config.toml` are read. No new configuration file is needed.
- **Editors.** Standard language server protocol. Any editor that supports it works.
- **Debugging and profiling.** Native tools, no plugins.
- **Leaving.** Deleting the store returns you to the official toolchain. The
  project itself was never modified.

### Scope of the first phases

| Item | Supported first | Otherwise |
| --- | --- | --- |
| Operating systems and architectures | Linux, macOS and Windows on x86-64 and AArch64 | Fall back to the official toolchain |
| Language features | Stable Rust, plus the unstable features the standard library itself uses | Nightly features in user code: best effort, otherwise fall back |
| Build types | Development builds and tests | Release builds are done by the official toolchain during the transition |
| Cross-compilation | Not supported | Fall back to the official toolchain |

## What is reused

Skiff writes the query system, the store, the scheduler and artifact patching
itself. Everything else reuses existing work where it can.

| Part | Existing work | Use |
| --- | --- | --- |
| Semantic core | The [`ra-ap-rustc_*` libraries](https://rustc-dev-guide.rust-lang.org/solve/sharing-crates-with-rust-analyzer.html): trait solving, type layout, pattern analysis, lexing | Direct dependency |
| Front-end architecture | rust-analyzer's demand-driven incremental query architecture | As a model, completed to the precision a compiler needs |
| Development back end | The [TPDE](https://arxiv.org/abs/2505.22610) single-pass back-end framework | Adapted to Skiff's intermediate representation |
| Release back end | LLVM | Used directly |
| Linking | Wild or mold | Embedded, to produce executables and images |
| Dependency resolution | Cargo | Called as a library |
| Symbol service | The [debuginfod](https://ubuntu.com/server/docs/how-to/debugging/about-debuginfod/) protocol and the Windows symbol server protocol | Server side implemented by Skiff |
| Verification | rustc's test suite and the crates on crates.io | Reference for comparison |

### Relation to the official roadmap

Several items on the Rust project's
[Fast Builds roadmap](https://goals.rust-lang.org/2026/roadmap-fast-builds.html)
point the same way as Skiff: an experimental TPDE compilation option, the
parallel front end, Relink Don't Rebuild, target directory size reduction,
incremental linking with Wild, crate slicing, and better build parallelisation.
They improve the existing architecture one item at a time, spread over 2026 and later.

Skiff differs in three ways: the unit is the function rather than the crate, the
editor and the compiler share one engine, and resources are managed per machine
rather than per project. Skiff can benefit from, or reuse, every piece of that
official work.

## Limits, risks and open questions

Every performance figure in this document is a design target. None has been measured.

### Limits of the performance promises

| Operation | Cost |
| --- | --- |
| Editing a function body | Proportional to the size of the change |
| Editing a type definition, adding or removing a trait impl, editing a macro | Proportional to the number of affected functions. Changing a widely used type is still slow. |
| First build | At least one full semantic check of every referenced crate, once per machine and configuration. C dependencies must be compiled the first time. |
| Type checking | A single function is not checked faster than by rustc, since the solver is the same. The gain is checking fewer functions. |
| Release builds | Optimisation is still done by LLVM. The gain on a first build is limited. |
| Disk saved by sharing alone | On the one machine measured, one copy per dependency build unit would save 19% of the build output, and one copy per package, an upper bound, 32%. More than half of the output derives from the workspaces' own code and is not touched by sharing. |
| Disk saved by leaving out debug info | 38.85% of the build directory of the one project measured. The largest lever measured so far. |
| Disk saved by function-level sharing of dependencies | Small. The candidate artifacts were 5.78 GiB in the sample measured, and the saving is some unknown part of that. |
| CPU saved by sharing | On the same machine, 58.6% of the dependency artifacts on disk were extra copies of an existing build unit. Sharing with single flight avoids those compilations. |

### Risks

| Risk | Consequence | Response |
| --- | --- | --- |
| Behaviour differs from rustc | A program passes in development and fails at release, or the reverse | Continuous comparison. Release builds use the official toolchain during the transition. |
| The standard library is coupled to compiler internals | Any Rust release can require an engine update. The interfaces of the shared libraries are unstable too. | Follow nightly daily and learn of breakage 6 to 12 weeks ahead |
| Front-end precision | An editor-grade front end may say "unknown". A compiler may not. | This is the largest piece of engineering. Progress is measured by the comparison pass rate. |
| The single-pass back end and image patching are young | Less mature than the other parts | Fall back to unoptimised LLVM and ordinary linking |
| Memory use | A compiler needs more information than an editor | Machine-wide budget plus memory mapping. Must be measured. |
| Development and release paths differ | Two back ends can behave differently. Targets that use the dynamic image add a second link mode. | The same tests run on both paths |
| Background work costs power | Background checks and spot-checks work against "frugal" | Leftover budget only, paused on battery |

### Open questions

- What is function granularity worth? For dependency disk space the answer so
  far is "little": in the sample measured, the candidates for function-level
  sharing were 5.78 GiB, and that is the size of the candidate artifacts, not a
  saving. The case for function granularity therefore rests on incremental speed
  and on the workspace's own code, and neither has been measured.
- How should the superseded artifacts be evicted when debug info is restored
  for a dependency? Without eviction the variant uses more disk than full debug info.
- How does the rebuild time of a downstream test crate change when the crate is split into smaller ones? This decides whether the edit cycle needs a new front end or only a different crate layout. When Relink Don't Rebuild becomes available it must be measured first.
- Why does the first run of a new binary cost about 0.9 s under one launching host and milliseconds under another, and can a coding agent avoid it?
- Does the pool stay clean when the writer is killed in the middle of publishing?
- Is running four worktrees' programs from one shared build directory a
  supported use of Cargo, and should the wrong-program result be reported upstream?
- Which targets can safely share a dynamic image? The rule is not yet defined.
  Where it is off, each test binary still takes its own disk space.
- What is a sensible default memory budget? This needs measurement on large projects.
- At what comparison pass rate do release builds move to Skiff?
- What mechanism provides debug symbols on demand on macOS?
- What mechanism traces the files a build script reads, on each of the three operating systems?
- Should prebuilt dependency analysis be downloadable? If so, how are signing and trust designed?
- Package name: `skiff` is taken on crates.io. The published package and command names are undecided.

## Roadmap

The roadmap has five phases. Progress is decided by gates, not dates.

```mermaid
flowchart TB
    p0["Phase 0: validate the assumptions<br/>scan existing projects for duplication; measure check against full build"]
    g0{"Gate: measured duplication and gap<br/>reach a threshold (to be set)"}
    p1["Phase 1: sharing on the official toolchain<br/>a read-only pool of external units per repository, private build directories;<br/>quota and eviction, path remapping, debug info policy"]
    g1{"Gate: two worktrees of one repository with different lockfiles build concurrently,<br/>a common dependency unit is compiled once and stored once;<br/>at least 12 GiB less disk, measured by rebuilding, debugging intact;<br/>four worktrees with different edits each run their own value;<br/>one week of daily use on a real repository"}
    p2["Phase 2: front end<br/>query system plus the shared semantic libraries;<br/>one pinned rustc version; takes over editor and check"]
    g2{"Gate: counterexamples 1 and 2 agree in the three-way comparison;<br/>accept and reject results match on the top crates"}
    p3["Phase 3: development back end<br/>single-pass back end, shared object files, image patching,<br/>symbol service, affected-tests-only"]
    g3{"Gate: the image-patching acceptance case passes;<br/>the 0.2 s target is reported as p50 and p95"}
    p4["Phase 4: release builds<br/>LLVM path with function-cluster caching;<br/>takes over releases once the comparison passes"]
    p0 --> g0 --> p1 --> g1 --> p2 --> g2 --> p3 --> g3 --> p4
```

Phase 1 does not write its own store. External dependencies live in one
read-only pool per machine and every tree keeps a private build directory; see
"Sharing and the store". If a gate is not passed, work stops for a reassessment
instead of continuing.

The later phases are justified by the edit cycle: 5 s or more from saving a
change to seeing its result. Three measurements say where to look.

- **The downstream crate is rebuilt whole.** About 4.1 s is the compiler
  rebuilding one test crate. Moving the edited function into a small crate of
  its own did not help: the test crate was still rebuilt. Linking is 0.33 s and
  a faster linker was slower. Type checking is 0.16 s.
- **The first run of a new binary depends on who starts it.** On macOS the first
  run of a newly linked binary cost about 0.9 s when started by the coding
  agent's host application and a few milliseconds when started from Terminal. A
  control in one terminal showed no speed-up from the developer tools exemption,
  and the host application was slow with the exemption on. The cause is not
  established. This cost is reported separately and is not counted as compile time.
- **Macro expansion was a property of the project.** Its largest part was one
  1.64 MiB file included 76 times. Embedding it once cut the edit cycle from
  4.96 s to 4.32 s at p50 with the same test results. The compiler's proc-macro
  cache recovered 0.1 s. It is not a general lever.

The later phases therefore have one target: not rebuilding a downstream crate
after an edit that does not change what it sees. The official Relink Don't
Rebuild work aims at the same thing, and its switch was not available on the
nightly measured, so no existing tool covers it today. Before anything is built,
one cheap experiment comes first: split the large test crate and see how the
rebuild time changes. If smaller crates are fast enough, a new compiler front
end may not be needed for this.

### Measuring phase 0

Phase 0 answers four questions with read-only measurements. The first has been
answered for one machine; see [measurements.md](measurements.md).

- **How much duplication is on this machine?** `tools/skiff_scan.py` walks the
  existing projects and reports how many copies of each dependency are on disk,
  how many of them are the same build unit, and whether the duplication is
  between worktrees of one repository or between repositories.
- **Why do packages have several build units?** Section 5 of the same script
  attributes the extra units to another toolchain, platform, profile, feature
  set, compiler flags, or upstream-only differences.
- **How much of the disk is debug info?** Build one large project with and
  without debug info into separate directories and compare the sizes. The
  commands are in [measurements.md](measurements.md).
- **How much does skipping machine code save?** On the largest real project, run
  the two lines below and compare the time and the size of `target`.

```
cargo clean && time cargo check --all-targets && du -sh target
cargo clean && time cargo test --no-run && du -sh target
```

These give upper bounds on the potential. None of them can verify the 0.2 s target.

### Measuring the 0.2 s target

Fix the machine and the toolchain. Change the return value of a leaf function.
Start timing at the save and stop when the process first prints the new value.
Measure with one worktree and with four concurrent worktrees, and report p50 and p95.

### The phase 1 gate

Decided on 2026-12-08, after the measurement "how far a pool per lockfile
reaches". Each step stops the work for a reassessment if it fails.

| Condition | How it is judged |
| --- | --- |
| Units are shared across lockfiles inside one repository | Two worktrees of one repository with different lockfiles build concurrently; a dependency unit they have in common is compiled once and stored once; program output and test results equal each tree's own plain Cargo build; no E0460 or other error caused by reuse |
| Less disk on builds for the host | Measured, not estimated, on the four repositories that are built on the host itself (12 build directories): rebuilt in `/tmp` through the tool, `build` and `test --no-run` in the dev profile, against plain Cargo with one target directory each, on the same toolchain and the same volume, counting only trees that build in both. The figure to reach is set after a first clean measurement; the earlier 12 GiB was estimated over all old build directories, many of which were not built this way |
| Less disk on the repository built inside Linux | The same comparison for the repository that is an operating system and cannot be built on the host (18 build directories), in its real build environment and with its real commands, which use `--release` and `--target`. First the tool has to be shown to work inside a container |
| Four worktrees with different edits each get their own result | Passed on the host and on Linux |
| Debugging intact | Local code debugs as with plain Cargo. From the worktree root nothing is configured; elsewhere the debugger takes a configuration file the tool generates. Stepping into a dependency needs `--debug-deps` first |
| A week of daily use | Agents build one real repository through the tool for a week, behind a `cargo` forwarder on `PATH`. No wrong result, checked once against plain Cargo during the week; no manual disk cleanup under the quota; the share of fallbacks is reported |

The experiment for the first row passed on the host on 2026-12-08 for two
lockfiles of project A where one adds packages and changes none, and on Linux
for changed versions and a changed git revision. The four tool changes are in
since then and passed on the host the same day. See
`docs/measurements.md`.

The disk condition was split in two on 2026-12-09. The first measurement built
all 32 directories for the host in the dev profile, and 20 of them failed
under plain Cargo too: three of the seven repositories are built for other
targets, the largest of them inside Linux. The two directories of the two
embedded repositories are left out of the gate for now. `--release`,
`--profile` and `--target` are pooled since then.

Measured on the host on 2026-12-10 for the first disk condition, 10 trees:
11.132 GiB less through sharing alone, 19.309 GiB less with the incremental
caches of idle trees deleted as well, against 33.402 GiB with plain Cargo.
Both figures stand as the result and the condition counts as passed: sharing
alone is 0.868 GiB short of the 12 GiB first asked for, and with the cleanup
that daily use will have on it is well past it. The cleanup is paid for with
one slow build per worktree that comes back into use.

Measured the same day for the second disk condition, the 17 of 18 trees that
build: 5.602 GiB less through sharing alone and 7.162 GiB less with the
cleanup, against 12.818 GiB with plain Cargo, in the repository's real
container with its real commands. All its builds together took 396 s through
the tool against 721 s.

The second disk condition counts as passed as well, decided on 2026-12-14 on
these figures: no figure to reach had been set before the measurement. Of the
gate only the week of daily use is open, which started the same day.

The week of daily use, measured on the host from 2026-12-18 to 2026-12-25
with the tool at 2df9454: 1,992 invocations in 72 worktrees, 2.91% of them
fell back to a private build, 94.30% of the external units were not
compiled. Test results equal plain Cargo's on a copy of project A, compared
on 2026-12-17 and again on 2026-12-30. The managed total stayed under the
80 GiB quota by eviction. Two things are open before the condition is
judged: whether the user cleaned build directories by hand during the week,
and an error loading a dynamic library that one comparison met on the
toolchain project A pins (1.91.1), of which only a mention has been seen
here. The decision is the user's. See `docs/measurements.md`.

Order: the experiment for the first row, then the tool changes it justifies
(pool per repository, eviction of single units, the `cargo` forwarder, generated
debugger configuration), then a full acceptance run on the host, then the 12 GiB
measurement and the week of use side by side.

For the trial the stable toolchain is used with `RUSTC_BOOTSTRAP=1`, which also
reaches rustc and build scripts and can change what a few packages compile.
Whether to move to a nightly instead is open. The tool stays in Python until
the gate is passed.

### After phase 1: sharing across repositories

Sharing between different repositories comes after phase 1. Measured on the 53
build directories, it is estimated to add 0.709 GiB to what sharing inside
repositories gives, and one pool for the whole machine would make unrelated
repositories wait for one another's writer. See
[adr/0001](adr/0001-one-pool-per-repository-shared-by-unit.md).

Numbers the first milestone publishes: compilations of a common dependency
unit (target: one), disk added by a second worktree, disk saved by the
rebuild above, foreground wait with four concurrent worktrees, and the share of
builds that fell back to plain Cargo.

## First review

The first review recommended keeping the core design: one store and one
scheduler per machine, and each computation executed once. It raised eight
points, three of them with reproduced counterexamples. All eight are
incorporated above. Details are in [review-01.md](review-01.md).
