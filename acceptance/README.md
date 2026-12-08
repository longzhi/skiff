# Acceptance cases

Small, runnable cases that any Skiff implementation must get right. Each one
started as a counterexample to the design. The official toolchain is the
reference: a case records what cargo and rustc do, and a candidate tool must do
the same.

| Case | What it shows | Reference result |
| --- | --- | --- |
| [01-impl-in-fn-body](cases/01-impl-in-fn-body) | An `impl` written inside a never-called function is still global | Variant B fails with E0034 |
| [02-unreachable-dep-error](cases/02-unreachable-dep-error) | A type error in dependency code that is never called still fails the build | Variant B fails with E0308 and the program does not start |
| [03-image-identity](cases/03-image-identity) | One object file observes a different owning image under static and dynamic linking | Standalone demo, see below |
| [04-shared-build-dir](cases/04-shared-build-dir) | Trees with different source that share a build directory can run each other's program | Standalone demo, see below |

## Running

```
python3 acceptance/run.py --mode clean     # fresh build before every step
python3 acceptance/run.py --mode cached    # keep the build cache between steps
```

For each case the runner copies `base/` to a scratch directory, applies the
variants in order (A, B, A), and runs `<cmd> run --quiet` after each. It compares
the exit code, whether the program started, its output and the compiler error
codes with `expected.json`.

To test a candidate tool, pass it as the command:

```
python3 acceptance/run.py --cmd skiff --mode clean
python3 acceptance/run.py --cmd skiff --mode cached
```

Together with the clean cargo run this is the three-way comparison from the
design. A candidate that fails when clean has a front-end defect. A candidate
that fails only when cached reused a stale result.

`python3 acceptance/run.py --record` rewrites every `expected.json` from the
current run. Use it only with the reference toolchain.

## Case 03

Case 03 exercises link modes, which Skiff does not have yet, so it is not wired
into the runner. `sh cases/03-image-identity/demo.sh` builds one C object file,
links it both ways and prints which image the code believes it lives in. It
needs a C compiler and runs on Linux and macOS.

## Case 04

Case 04 came from measurement. `sh cases/04-shared-build-dir/demo.sh` creates
four copies of one package that return 40, 41, 42 and 43, builds them with
separate build directories and with one shared build directory, and prints what
each tree's program outputs. With cargo 1.97.0 on Linux the shared run printed
40 four times while every build succeeded. A sharing scheme passes when every
tree prints its own value. The script does not fail when the hazard is absent,
so it keeps passing if a later Cargo changes this behaviour.

## Adding a case

1. Create `cases/NN-short-name/` with a `base/` Cargo project that has no
   external dependencies and an empty `[workspace]` table in its root manifest.
2. Print `skiff-acceptance: started` as the first line of `main`, so the runner
   can tell whether the program started.
3. Put the files that change in `variants/a/`, `variants/b/` and so on, at the
   same relative paths as in `base/`.
4. Write `case.json` with `title`, `why`, `requires`, `run_in` and `steps`.
5. Run `python3 acceptance/run.py --record --case NN` with the official
   toolchain, check the recorded result by eye, and commit `expected.json`.

Case 05 exercises process-kill recovery for the [external dependency pool prototype](../docs/external-pool-prototype.md). Run it separately with the documented nightly.
