# One pool per repository, shared by unit

A **Pool** belongs to one repository and one toolchain, and all worktrees of that
repository share its **Units** whatever their lockfiles. We first keyed pools by
the whole `Cargo.lock`; measured on 53 build directories, that reaches an
estimated 5.954 GiB at most, while sharing across lockfiles inside a repository
is estimated at 19.611 GiB more and going across repositories adds only
0.709 GiB to that.

## Considered Options

- **A pool per lockfile.** What the tool did first. Dropped: worktrees on
  different branches rarely have the same lockfile, so most of the duplication
  stayed out of reach.
- **One pool for the machine.** Dropped for now: a pool has one **Writer** at a
  time, so unrelated repositories would wait for each other, for 0.709 GiB.

## Consequences

- Cargo's unit directory hash does not tell two revisions of a git dependency
  apart. A package that comes from git, or depends on one that does, therefore
  gets a pool directory named after its exact source and the exact sources of
  everything it depends on. A registry package gets one directory named after
  the package; inside a directory the choice of unit is Cargo's.
- Files in a pooled unit name other pooled files through the build directory
  of the worktree that compiled it. A worktree's links into the pool must
  therefore never move or disappear while the pool exists. Links to registry
  packages never move; for the others a worktree has one build directory per
  combination of directories.
- A pool only grows as lockfiles change, so eviction has to work on single
  units, not on whole pools.
- Sealed units cannot be rewritten, and Cargo rewrites a unit when one of its
  dependencies is rebuilt. Eviction therefore removes everything last used up
  to a point in time, with one time per invocation, so that no unit is kept
  without its dependencies.
- The pool key holds the rule for debug info, not the per-package settings it
  expands to, or every lockfile would get its own pool again.
