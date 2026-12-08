# Review 01

The first review of the design, 2026-12-08. It recommended keeping the core: one
content-addressed store and one scheduler per machine, shared by all projects
and worktrees, with each computation executed once and valid results reused by
new projects. It suggested that phase 1 deliver build-unit sharing on top of
Cargo and rustc, with function-level reuse of analysis and machine code as an
explicit later acceptance goal.

It raised eight points. Counterexamples for points 1, 2 and 6 were reproduced on
macOS ARM64 with rustc 1.98.0. The performance figures in the design remain targets.

## 1. Is deciding reuse from signatures and layouts complete?

**No.** A plain function that is never called can define a trait impl in its
body. Adding only `impl B for S {}` inside such a function made `S.tag()` in
another function, legal before, fail with E0034 because two candidate methods
now exist. Neither signature changed.

*Recommendation.* Decide reuse from the inputs each query actually read. Method
lookup depends on the set of candidate impls, the machine code of a generic
instance depends on the generic function's body, and cross-procedural
optimisation can depend on optimisation facts about functions that were not
inlined. Type checking and code generation should be able to hit the cache separately.

*Design change.* The two-level interface/implementation hash was replaced by
recorded query inputs. See "Deciding reuse" in the design. Acceptance case 01.

## 2. Does processing only reachable code change build results?

**Yes.** The application called only `ok()` of a dependency. A private,
never-called function in the dependency was changed to `fn unused() -> u32 { "wrong" }`.
`cargo run` still failed with E0308 and the program did not start.

*Recommendation.* The editor may show partial results early. A Cargo-compatible
build must hold the complete semantic check for the current configuration before
it reports success or starts the program. A valid check completed by one project
can be reused by others. Machine code can still be generated on demand, but
reachability must cover function pointers, vtables, drop glue, exported symbols
and link-section registrations.

*Design change.* "Check everything, generate on demand". Acceptance case 02.

## 3. How much semantics do the eight shared libraries cover?

They provide algorithms: lexing, type representation, trait solving, layout and
pattern analysis. The hardest part to keep aligned over time is the full chain
from name resolution and type inference to MIR construction and borrow checking.
A front end that emits one lifetime constraint too few can accept a wrong
program while calling the same solver.

*Recommendation.* Pin one rustc version first. Verify cases that must pass and
cases that must be rejected, then state the supported scope from the results.

*Design change.* "Pinning a rustc version".

## 4. How can rechecks be narrowed when impls are added or removed?

Record the candidate sets that were consulted, including "there was no candidate
at the time". Index by trait and receiver type and track blanket impls
separately. When an impl is added, redo the queries that read a related index
entry first. If the result of the solve is the same, stop propagating to
callers. The counterexample from point 1 serves directly as an acceptance case.
A widely applicable blanket impl can still trigger a large recheck.

*Design change.* "Narrowing rechecks when impls change".

## 5. After patching in place, how are unwinding and line numbers kept right?

Even when a function's entry address is unchanged, its stack frame and the
destructors that must run on a panic can change.

*Recommendation.* The first version supports patching followed by a restart.
Produce a complete new image first, updating machine code, relocations, unwind
and cleanup tables, line numbers and the build ID together, then publish it for
the next launch. For acceptance, make a function outgrow its slot, add a local
with a `Drop` implementation and trigger a panic. Check that the destructor runs
exactly once, that backtrace and breakpoint line numbers are right, and that
crash records of the old build still find the old symbols.

*Design change.* "Patch, then restart", and the image-patching acceptance case.

## 6. Which programs behave differently with a shared dynamic image?

The same C object file was linked statically and dynamically, and `dladdr` was
asked which image an internal static variable belongs to. Static linking
returned the main program, dynamic linking the shared library. Programs that
find resources by module location can therefore open different files. Libraries
such as `linkme`, which rely on the linker to collect registrations, also need
their enumeration verified across images.

*Recommendation.* Keep sharing object files machine-wide. A program that needs
specific link behaviour takes the same object files from the store and links its
executable from its own manifest. Targets that keep the same behaviour can go
further and share a final dynamic image.

*Design change.* Shared object files by default, the dynamic image optional.
Acceptance case 03.

## 7. Which goal is riskiest, and what is the smallest experiment?

The riskiest is the part of "good" that says build results match rustc. Two
packages are enough: turn points 1 and 2 into cases and build the legal version
A, the broken version B and the restored version A in order. At each step
compare clean rustc, clean Skiff and Skiff reusing the previous step's cache, on
exit status, whether the program started, and its output. This separates
front-end errors from stale caches.

The 0.2 s target needs its own measurement: fixed machine and toolchain, change
a leaf function's return value, time from save to the first output of the new
value, report p50 and p95 with one and with four concurrent worktrees. Comparing
`check` and `test --no-run` after two `cargo clean` runs cannot verify it.

*Design change.* "The minimal experiment" and "Measuring the 0.2 s target".
`acceptance/run.py` implements the reference side.

## 8. Which direction deserves investment first?

Deliver "the second project benefits directly". Take two independent
repositories, build a common dependency in the same configuration concurrently
for the first time, and verify it is compiled once and stored once. Then enable
a feature that affects function A in one project only and verify that the type
check of function B still hits; if its code-generation inputs are the same, its
machine code should hit too. Finally compare each side with its own clean rustc build.

The first milestone should publish four numbers: actual compilations of the
common dependency, physical disk added by the second project, foreground wait
with four concurrent worktrees, and the share of requests that fell back to the
official toolchain.

*Design change.* "Phase 1 acceptance experiment".

## After the review: the measurement

The scan that followed is recorded in [measurements.md](measurements.md). It
confirmed that same-machine sharing has a clear benefit, that the largest
confirmed opportunity is several build directories of one repository, and that
directly reusable identical artifacts between independent repositories exist but
are few. Function-level reuse should be evaluated against that whole-file
baseline, by measuring how much more analysis and machine code can be reused
across different feature sets.
