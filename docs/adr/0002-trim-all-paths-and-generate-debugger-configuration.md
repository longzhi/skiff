# Trim all paths and generate the debugger configuration

Pooled builds trim every path (`trim-paths = "all"`), so debug info holds
relative paths and a debugger started outside the worktree root needs a source
mapping. The tool writes that mapping as a configuration file for LLDB and gdb
instead of asking for it by hand.

## Considered Options

- **Trim only macro and diagnostic paths.** Debuggers then need no
  configuration at all; measured, it works. Rejected because it gives up two
  properties: the libraries of local packages embed the worktree path, so the
  same source in two worktrees no longer produces identical artifacts, which
  sharing local code later depends on; and some pooled libraries embed the build
  path of whichever worktree compiled them, the cause of the E0460 mismatches
  measured earlier.

## Consequences

- A string the source itself builds from `env!("CARGO_MANIFEST_DIR")` keeps the
  absolute path. Trimming cannot and should not change it.
