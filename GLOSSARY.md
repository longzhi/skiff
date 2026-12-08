# Skiff

Skiff shares the build output that worktrees on one machine have in common, so
that many projects and worktrees can be built side by side without repeating
compilations or filling the disk.

## Language

### What is stored

**Pool root**:
The one directory on a machine that Skiff manages. It holds every **Pool** and every **Private directory**, and the quota applies to it as a whole.

**Pool**:
The external **Units** shared by all worktrees of one repository under one toolchain and one set of compiler flags.
_Avoid_: Sub-pool, cache, store

**Unit**:
One build unit as Cargo defines it: one package compiled one way. The smallest thing a **Pool** shares or evicts.
_Avoid_: Artifact, crate, package

**Generation**:
A read-only snapshot of a **Pool**. A **Reader** is pinned to one; a **Writer** publishes the next.
_Avoid_: Version, snapshot

**Private directory**:
The build directory of one worktree, holding the output of its local packages and its incremental cache. Never shared.
_Avoid_: Target directory, view

### What a build does

**Reader**:
A build that finds every external **Unit** it needs in the current **Generation** and adds nothing to the **Pool**.

**Writer**:
A build that needs a **Unit** the **Pool** lacks and publishes a new **Generation** containing it. A **Pool** has one at a time.

**Fallback**:
A build the **Pool** cannot serve, run by plain Cargo in the **Private directory**. It gives the result plain Cargo gives and shares nothing.
_Avoid_: Private build
