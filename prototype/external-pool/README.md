# External dependency pool: prototype

The starting point for phase 1. It shares compiled external dependencies between
source trees through one read-only pool, while each tree keeps a private build
directory for its own packages.

**This is a prototype, not the tool.** It was written and measured on one
machine, and it is pinned to the internal build-directory layout of one Cargo
nightly. It has not been run on any other toolchain or operating system.

## Requirements

- Cargo 1.102.0-nightly and the matching rustc. The script refuses any other Cargo.
- An ordinary (non-root) user, because the pool is protected by removing write permission.
- POSIX file locks, symbolic links and atomic rename within one file system. macOS and Linux only.
- Python 3.8 or later, standard library only. The acceptance script also needs Git.

## How it works

`external_pool.py POOL TREE` builds `TREE` with `cargo build --frozen`.

1. **What is external.** `cargo metadata` lists the packages. A package without a
   source is local: workspace members and path dependencies. A package with a
   source is external, unless a local package has the same name; then both stay
   private.
2. **The private view.** Each tree gets a private build directory and target
   directory. Inside the build directory, the directory of every external
   package is a symbolic link into the pool. Everything else is created by Cargo
   in the private area.
3. **Checking where artifacts land.** Every artifact path Cargo reports is
   resolved and compared with where it should be. A local artifact in the pool,
   or an external one outside it, aborts the build.
4. **Cold pool.** The first builder takes a writer lock, builds into a new
   generation, records the SHA-256 of every file, removes write permission from
   the generation, and switches the `current` link to it with an atomic rename.
5. **Warm pool.** Later builders pin `current` and build as readers. A reader
   fails if any external unit is not fresh.
6. **After a kill.** The kernel releases the lock. A generation that was never
   sealed is not reused; the next writer builds a new one.

`measure.py` wraps a build with a counting `RUSTC_WRAPPER` (`rustc_count.py`) and
checks that the number of external compiler invocations equals the external
units Cargo reported minus the fresh ones. `historical_count.c` is the forwarder
used in the earlier host measurements, kept for reference.

## Acceptance

```
export CARGO="$(rustup which --toolchain nightly cargo)"
export RUSTC="$(rustup which --toolchain nightly rustc)"
TMPDIR=/tmp python3 four_trees.py > result.json
```

It creates four git worktrees at one commit, gives their local path dependency
different return values, builds all four at once, and then runs each tree's own
binary. `acceptance.json` is one recorded run.

| Round | Output, in tree order | External fresh / requested | External compiler invocations |
| --- | --- | --- | --- |
| Empty pool, concurrent | 40, 41, 42, 43 | 6 / 8 | 2 |
| Warm pool | 40, 41, 42, 43 | 8 / 8 | 0 |
| Warm pool, values reversed | 43, 42, 41, 40 | 8 / 8 | 0 |

## Known limits

These are the gaps between this prototype and the phase 1 tool.

- **One pool per lockfile.** The compatibility key contains the digest of the
  whole `Cargo.lock`. Trees of one repository at the same lockfile share a pool.
  Two different repositories cannot, and neither can a tree whose lockfile has
  changed. This covers the largest measured opportunity, worktrees of one
  repository, and not sharing between repositories.
- **Whole generations only.** A pool is built complete by one writer for one
  project. A second project cannot add the units it is missing.
- **A reader with a cold unit fails.** There is no fallback to building that
  unit privately.
- **No eviction.** Old and abandoned generations are kept forever. The quota is
  not implemented.
- **Depends on an unstable layout.** The view relies on per-package directories
  in the build directory of one nightly. The stable toolchain uses a different layout.
- **Only `cargo build`, default host, dev profile.** No `test`, `run` or `check`,
  no extra arguments, no other profiles or targets.
- **Features, profile, target, Cargo configuration and build-script environment
  are not in the key.** The caller has to keep them compatible.
- **No path remapping.** Artifacts in the pool embed the writer's private view path.
- **Crash safety is tested for a killed process, not for power loss.**
- **Not run by the project's CI**, which uses the stable toolchain.
