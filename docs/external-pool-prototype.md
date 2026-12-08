# External dependency pool prototype

This POSIX prototype gives each source tree its own Cargo build view and target directory. Only named external packages use physical build units from a shared generation. Local packages, including path dependencies, remain private. A name shared by a local and an external package stays private.

## Run

Use Python 3.8 or later and an ordinary user account. The tested pair is Cargo 1.102.0-nightly (17f7fa48a) and rustc 1.102.0-nightly (0d885462f). The script checks the Cargo version family and verifies that the reported artifact paths match its assumptions about the internal debug/build layout.

```sh
export CARGO="$(rustup which --toolchain nightly cargo)"
export RUSTC="$(rustup which --toolchain nightly rustc)"
pool=$(mktemp -d)
python3 tools/external_pool.py "$pool" "$tree_a"
python3 tools/external_pool.py "$pool" "$tree_b"
python3 tools/external_pool.py "$pool" "$tree_a" --refresh
```

Each tree must have a lockfile. Fetch its dependencies in advance: both metadata and build use `--frozen`. The command prints the role, generation, external and Fresh counts, and the private target directory. The writer keeps its private view at a stable path because build scripts can embed that path. Readers pin one immutable generation for the whole build.

The script sets `CARGO_BUILD_BUILD_DIR` and `CARGO_TARGET_DIR` per invocation. `CARGO` selects the executable. `RUSTC`, `CARGO_HOME`, `RUSTFLAGS` and `CARGO_ENCODED_RUSTFLAGS` are inherited. Use one pool per compatible set of source trees with the same lockfile, compiler, target, features, Cargo configuration, registry sources and build-script inputs. The manifest checks the lockfile digest, tool versions, external IDs and Rust flags. The caller owns compatibility for the other inputs. This prototype accepts a default, host-target dev build. A change to the target, features or external environment needs a new pool.

## Publication and recovery

One writer holds a kernel file lock from election to publication. It records the intended generation, builds in a new directory, hashes the external files into a manifest, removes write permissions and atomically replaces the `current` symlink. A reader can continue using the previous generation during a refresh. Readers never use the staging path. Keep the root on one local filesystem.

After a process kill the kernel releases its lock. If the recorded generation matches `current`, the next invocation clears the intent and reuses the sealed pool. Otherwise the next writer builds a new generation. A surviving Cargo child from the killed writer can only finish in the abandoned generation. The prototype retains abandoned and old generations. Delete an experiment root only after all writers, child processes and pinned readers have exited.

The manifest detects changes during the acceptance test. An ordinary build does not rehash the whole pool on each hit. Read-only modes assume cooperative tools under one user account. Power loss, untrusted build scripts, garbage collection and incremental publication of individual units are outside this experiment.

## Crash acceptance

```sh
python3 acceptance/cases/05-pool-publish/crash.py
```

The test creates a local Git dependency and four source trees. It runs actual Cargo processes. A dependency build script signals after writing the first half of a file. The other injection points bracket sealing and the atomic rename. The parent sends SIGKILL to the publisher and lets its child finish if still alive. An independent observer pins each public snapshot, hashes its files and verifies the two halves of the probe. After each kill, four fresh invocations check recovery and the values 40 through 43. The case prints per-trial JSON and retains its temporary directory for inspection.
