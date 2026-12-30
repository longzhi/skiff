#!/usr/bin/env python3
"""Run a Cargo command for one worktree against a shared, read-only pool of
external dependencies.

    skiff_pool.py POOL DIRECTORY_IN_PROJECT [--max-bytes N] [--refresh] [--debug-deps all|NAME,...]
                  [--report FILE] -- test --no-run

Scope of this version: the worktrees of one repository, whatever their
lockfiles, share one pool under POOL/pools/ per toolchain and debug choice.
A unit is reused by every worktree whose lockfile resolves the package and
everything it depends on to the same sources. Local packages are always
built in a build directory private to the worktree.

How one invocation goes:

1. Reader. Pin the current generation of the pool and run Cargo with a
   private build directory whose external package directories are links into
   that generation. The generation is read-only, so this can only succeed if
   every external unit the command needs is already there.
2. Writer. If the reader could not finish for a reason other than an error in
   local code, take the writer lock, start a new generation seeded with hard
   links to every complete unit of the current one, run the same command
   again, keep the complete units, seal the generation read-only and switch
   `current` to it with one rename.
3. Private fallback. If the pool cannot serve the command at all (unsupported
   Cargo, unsupported arguments, unexpected layout, a writer that failed
   without a local error), run plain Cargo in a build directory private to
   the worktree. Slower, but always the same result as ordinary Cargo.

Afterwards superseded generations that no reader holds are deleted, and if
--max-bytes is set, idle worktrees first lose their incremental caches and
then units of pools nobody is using and idle private directories are
evicted, least recently used first. --incremental-idle-days deletes those
caches by age instead. Private directories of worktrees that no longer exist
are always deleted.
"""

import argparse
from contextlib import ExitStack, contextmanager, nullcontext
import fcntl
import hashlib
import io
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid

LAYOUT_FLAG = "build-dir-new-layout"
TRIM_FLAG = "trim-paths"
TRIM_POLICY = 'profile.%s.trim-paths="all"'
POOLED = {"build", "b", "check", "c", "test", "t", "run", "r", "clippy"}
PRIVATE_ONLY_ARGS = ("--target-dir", "--config", "--manifest-path", "-Z")


WAITED = {}  # what this invocation waited for -> seconds
SAME_TREE = "waiting for another Cargo command in this worktree to end"


class Unsupported(Exception):
    """The pool cannot serve this command; the private fallback can."""


def log(text):
    sys.stderr.write("skiff-pool: " + text + "\n")


def checkpoint(name):
    """Tests replace this to interrupt a writer at a named point."""


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def version(tool, *args):
    return subprocess.check_output([tool, *args], text=True).strip()


@contextmanager
def flock(path, shared=False, blocking=True, waiting=None):
    """Yield True while the lock is held, or False if it was busy. `waiting`
    is said once if the lock is not free at once."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
        try:
            fcntl.flock(handle, mode | (0 if blocking and not waiting else fcntl.LOCK_NB))
        except BlockingIOError:
            if not waiting:
                yield False
                return
            log(waiting)
            since = time.time()
            fcntl.flock(handle, mode)
            WAITED[waiting] = WAITED.get(waiting, 0) + time.time() - since
        yield True


def remove_tree(path):
    """Delete a tree that may have been sealed read-only."""
    trash = path.with_name(".trash-" + uuid.uuid4().hex)
    try:
        path.rename(trash)
    except FileNotFoundError:
        return
    for directory, _, _ in os.walk(trash):
        os.chmod(directory, 0o700)
    shutil.rmtree(trash, ignore_errors=True)


def tree_bytes(*roots):
    seen, total = set(), 0
    for root in roots:
        for directory, _, files in os.walk(root):
            for name in files:
                try:
                    st = os.lstat(os.path.join(directory, name))
                except FileNotFoundError:
                    continue
                if (st.st_dev, st.st_ino) not in seen:
                    seen.add((st.st_dev, st.st_ino))
                    total += st.st_blocks * 512
    return total


def artifacts(tree):
    """The target directory a worktree's finished programs are in, if this
    tool has built there and Cargo marked the directory as its own."""
    try:
        target = Path((tree / "artifacts").read_text())
    except FileNotFoundError:
        return None
    return target if (target / "CACHEDIR.TAG").is_file() else None


def managed_bytes(root):
    """What the quota counts: the pool root and the target directories of
    the worktrees built through it. Cargo hard-links finished programs from
    the build directory, so the two overlap and are counted together."""
    private = root / "private"
    targets = [artifacts(tree) for tree in private.iterdir()] if private.is_dir() else []
    return tree_bytes(root, *filter(None, targets))


# ---------------------------------------------------------------- inputs

def split_command(command):
    """Return (command without --message-format, profile, the profile's
    directory name, targets named on the command line, the JSON message
    format the caller asked for or None)."""
    command = list(command) or ["build"]
    if command[0] not in POOLED:
        raise Unsupported("subcommand not pooled: " + command[0])
    own = command[1:command.index("--")] if "--" in command else command[1:]
    profile, targets, expect, fmt, kept = "dev", [], None, None, [command[0]]
    for arg in own:
        kept.append(arg)
        if expect:
            value, expect = (expect, arg), None
        elif arg in ("--profile", "--target", "--message-format"):
            expect = arg
            continue
        elif arg.startswith(("--profile=", "--target=", "--message-format=")):
            value = tuple(arg.split("=", 1))
        elif arg in ("--release", "-r"):
            value = ("--profile", "release")
        elif arg.startswith(PRIVATE_ONLY_ARGS):
            raise Unsupported("argument not pooled: " + arg)
        else:
            continue
        if value[0] == "--profile":
            profile = value[1]
        elif value[0] == "--target":
            targets.append(value[1])
        else:
            # The tool reads Cargo's JSON messages itself, so it can hand
            # them on. Of the formats for people it shows the usual one and
            # the short one, which Cargo renders into its JSON on request.
            if not value[1].startswith("json") and value[1] not in ("human", "short"):
                raise Unsupported("argument not pooled: --message-format=" + value[1])
            fmt = None if value[1] == "human" else value[1]
            del kept[-2 if kept[-2] == "--message-format" else -1:]
    if profile in ("test", "bench") or not profile.replace("-", "").replace("_", "").isalnum():
        raise Unsupported("profile not pooled: " + profile)
    check_targets(targets)
    kept += command[command.index("--"):] if "--" in command else []
    return kept, profile, {"dev": "debug"}.get(profile, profile), targets, fmt


def check_targets(targets):
    for target in targets:
        if not target.replace("-", "").replace("_", "").replace(".", "").isalnum() \
                or target.endswith(".json") or target == "host-tuple":
            raise Unsupported("target not pooled: " + target)


def trim_flags(cargo, cargo_version, root):
    """Return the Cargo flags that make trim-paths take effect, or None if
    this Cargo cannot trim paths. `cargo -Z help` is no guide: a Cargo can
    accept the profile setting without listing the flag. So build an empty
    package and look for the remapping in the compiler's arguments. The
    answer is kept per Cargo version."""
    ident = cargo_version + "|" + os.environ.get("RUSTC_BOOTSTRAP", "")
    cache = root / "probes" / (hashlib.sha256(ident.encode()).hexdigest()[:16] + ".json")
    if cache.is_file():
        return json.loads(cache.read_text())
    found = None
    with tempfile.TemporaryDirectory(prefix="skiff-probe-") as tmp:
        tmp = Path(tmp)
        (tmp / "src").mkdir()
        (tmp / "src" / "lib.rs").write_text("")
        (tmp / "Cargo.toml").write_text(
            '[package]\nname="skiff-probe"\nversion="0.0.0"\nedition="2021"\n[workspace]\n')
        env = {k: v for k, v in os.environ.items() if not k.startswith("CARGO_BUILD_")}
        for extra in ([], ["-Z" + TRIM_FLAG]):
            proc = subprocess.run(
                [cargo, *extra, "check", "--offline", "-v", "--config", TRIM_POLICY % "dev"],
                cwd=tmp, capture_output=True, text=True,
                env=dict(env, CARGO_TARGET_DIR=str(tmp / ("target-%d" % len(extra)))))
            if proc.returncode == 0 and "--remap-path-prefix" in proc.stderr:
                found = extra
                break
    cache.parent.mkdir(parents=True, exist_ok=True)
    partial = cache.with_name(cache.name + "." + uuid.uuid4().hex)
    partial.write_text(json.dumps(found))
    os.replace(partial, cache)
    return found


def toolchain(cargo, cargo_version, root):
    """Facts about the toolchain, asked once per Cargo version and compiler
    choice: each question starts a process, and several of them on every
    build cost more than a build that has nothing to do."""
    ident = json.dumps([cargo_version, os.environ.get("RUSTC"), shutil.which("rustc"),
                        os.environ.get("RUSTUP_TOOLCHAIN")])
    cache = root / "probes" / ("toolchain2-%s.json" % hashlib.sha256(
        ident.encode()).hexdigest()[:16])
    try:
        return json.loads(cache.read_text())
    except (FileNotFoundError, ValueError):
        pass
    rustc = os.environ.get("RUSTC", "rustc")
    facts = {
        "layout": LAYOUT_FLAG in subprocess.run(
            [cargo, "-Z", "help"], capture_output=True, text=True).stdout,
        # A Cargo that has the layout without the flag says so when given it.
        "layout_stable": "stabilized" in subprocess.run(
            [cargo, "-Z" + LAYOUT_FLAG, "-V"], capture_output=True, text=True,
            env=dict(os.environ, RUSTC_BOOTSTRAP="1")).stderr,
        "compiler": version(rustc, "-vV"),
        "sysroot": subprocess.run([rustc, "--print", "sysroot"],
                                  capture_output=True, text=True).stdout.strip(),
    }
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_name(".%s-%s" % (cache.name, uuid.uuid4().hex))
    tmp.write_text(json.dumps(facts))
    os.replace(tmp, cache)
    return facts


def metadata(cargo, cargo_version, host, targets, project, workspace, cache, relock=None):
    """`cargo metadata` for the project, kept in the worktree's private
    directory for as long as nothing it was computed from has changed: the
    lockfile, the manifests of all local packages, Cargo's configuration
    files and its environment."""
    def state(files):
        seen = {}
        for name in files:
            try:
                st = os.stat(name)
                seen[name] = [st.st_mtime_ns, st.st_size]
            except OSError:
                seen[name] = None
        return seen

    home = Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo")
    fixed = [cargo_version, host, targets, {k: v for k, v in sorted(os.environ.items())
                                   if k.startswith(("CARGO_", "RUSTUP_"))}]
    try:
        kept = json.loads(cache.read_text())
        if kept["fixed"] == fixed and kept["files"] == state(kept["files"]):
            return kept["meta"], kept["targets"]
    except (FileNotFoundError, ValueError, KeyError):
        pass
    files = [str(Path(directory) / ".cargo" / name)
             for directory in (workspace, *workspace.parents)
             for name in ("config.toml", "config")]
    files += [str(home / "config.toml"), str(home / "config"),
              str(workspace / "Cargo.toml"), str(workspace / "Cargo.lock")]
    before = state(files)
    if not targets:  # then Cargo's configuration may name some
        asked = subprocess.run(
            [cargo, "-Zunstable-options", "config", "get", "--format", "json-value",
             "build.target"], cwd=project, text=True, capture_output=True)
        if asked.returncode == 0:
            value = json.loads(asked.stdout)
            targets = [value] if isinstance(value, str) else list(value)
    ask = [cargo, "metadata", "--format-version=1",
           *(arg for platform in [host, *targets] for arg in ("--filter-platform", platform))]
    found = subprocess.run([*ask, "--locked"], cwd=project, text=True, capture_output=True)
    if found.returncode and relock is not None:
        # Typically a lockfile that Cargo has to update. The command as given
        # would do that, so Cargo does it here, the same way, and says so.
        before = state(files)
        found = subprocess.run([*ask, *relock], cwd=project, text=True,
                               stdout=subprocess.PIPE)
    if found.returncode:
        # Plain Cargo decides what to do, with the arguments as given.
        lines = (found.stderr or "").strip().splitlines() or ["no message"]
        raise Unsupported("cargo metadata failed: " + next(
            (line for line in lines if line.startswith("error")), lines[0]))
    meta = json.loads(found.stdout)
    manifests = [p["manifest_path"] for p in meta["packages"] if p["source"] is None]
    seen = dict(before, **state(manifests))
    if before == state(files):  # nothing changed while Cargo was reading
        tmp = cache.with_name(".%s-%s" % (cache.name, uuid.uuid4().hex))
        tmp.write_text(json.dumps({"fixed": fixed, "files": seen, "meta": meta,
                                   "targets": targets}))
        os.replace(tmp, cache)
    return meta, targets


def repository_of(workspace):
    """The directory all worktrees of the workspace's repository have in
    common, read from the files git leaves in the worktree: the repository
    itself may not be visible, as in a container that mounts one worktree.
    Outside git, the workspace."""
    for directory in (workspace, *workspace.parents):
        marker = directory / ".git"
        if marker.is_dir():
            return marker
        if marker.is_file():
            text = marker.read_text().strip()
            if text.startswith("gitdir:"):
                gitdir = Path(text.split(":", 1)[1].strip())
                gitdir = gitdir if gitdir.is_absolute() else directory / gitdir
                parts = gitdir.parts
                if "worktrees" in parts[:-1]:  # .../.git/worktrees/NAME
                    return Path(*parts[:len(parts) - 2])
                return gitdir
    return workspace


def inputs(cargo, project, workspace, debug_deps, root, profile="dev", targets=(),
           relock=None):
    """Return (key, external package ids -> names, extra cargo flags, policy,
    package names -> their directory in the pool).

    The key names one pool for all worktrees of a repository, whatever their
    lockfiles: it holds the toolchain, the repository and the rule for debug
    info, but no package list. The policy is that rule spelled out for this
    worktree's packages as --config arguments: paths are trimmed so that no
    artifact embeds a worktree or build directory, and external packages are
    built without debug info unless debug_deps names them (or is "all"),
    which gives those full debug info. Local packages keep the project's own
    debug setting. Each debug choice has its own pool."""
    cargo_version = version(cargo, "-V")
    unstable = "nightly" in cargo_version or os.environ.get("RUSTC_BOOTSTRAP") == "1"
    facts = toolchain(cargo, cargo_version, root)
    listed = facts["layout"] and not facts["layout_stable"]
    if listed and not unstable:
        raise Unsupported("this Cargo needs nightly for the per-unit layout")
    if not listed and not facts["layout_stable"] and "nightly" not in cargo_version:
        raise Unsupported("per-unit build layout not available: " + cargo_version)
    flags = ["-Z" + LAYOUT_FLAG] if listed else []
    compiler = facts["compiler"]
    host = next(line.split(": ", 1)[1] for line in compiler.splitlines()
                if line.startswith("host: "))
    tree = tree_dir(root, workspace)
    tree.mkdir(parents=True, exist_ok=True)
    meta, targets = metadata(cargo, cargo_version, host, list(targets), project, workspace,
                             tree / "metadata.json", relock)
    check_targets(targets)
    local = {p["name"] for p in meta["packages"] if p["source"] is None}
    # An external package that shares a name with a local one stays private:
    # the layout keys directories by name, and local code must never be pooled.
    packages = {p["id"]: p["name"] for p in meta["packages"]
                if p["source"] is not None and p["name"] not in local}
    policy = []
    trim = trim_flags(cargo, cargo_version, root)
    if trim is not None:
        flags += trim
        policy.append(TRIM_POLICY % profile)
    else:
        log("this Cargo cannot trim paths; artifacts will embed build paths")
    wanted = set(filter(None, debug_deps.split(",")))
    unknown = wanted - {"all"} - set(packages.values())
    if unknown:
        raise SystemExit("skiff-pool: --debug-deps: not an external package: "
                         + ", ".join(sorted(unknown)))
    # Full debug info for the packages asked for, whatever level the project
    # uses for itself: the point of asking is to inspect values in them.
    policy += ["profile.%s.package.%s.debug=%s" % (
                   profile, name, str("all" in wanted or name in wanted).lower())
               for name in sorted(set(packages.values()))]
    repository = repository_of(Path(meta["workspace_root"]))
    key = {
        "format": 6,
        "cargo": cargo_version,
        "rustc": compiler,
        "repository": str(repository),
        "flags": flags,
        "policy": {"trim": trim is not None, "debug": sorted(wanted)},
        "env": {name: os.environ.get(name) for name in (
            "RUSTFLAGS", "CARGO_ENCODED_RUSTFLAGS", "RUSTC_BOOTSTRAP",
            "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER")},
    }
    # Cargo names a unit's directory after the package name and a hash. For
    # registry packages that hash tells every version and dependency choice
    # apart, so one pool directory per package name serves all worktrees,
    # and a worktree's link to it never moves. That matters: files inside
    # pooled units name other pooled files through the link of whichever
    # worktree compiled them.
    #
    # The hash does not tell two revisions of a git dependency apart. A
    # package that is not from a registry, or depends on one that is not,
    # gets a directory named after its exact source and those of everything
    # it depends on. A worktree's links to such directories move when its
    # lockfile changes, so each combination of them gets its own view.
    edges = {node["id"]: node["dependencies"] for node in meta["resolve"]["nodes"]}
    sources = {p["id"]: p["source"] for p in meta["packages"]}

    def closure(start):
        seen, todo = set(), [start]
        while todo:
            for dep in edges.get(todo.pop(), ()):
                if dep not in seen:
                    seen.add(dep)
                    todo.append(dep)
        return sorted([dep, sources.get(dep)] for dep in seen)

    def registry(source):
        return bool(source) and source.startswith(("registry+", "sparse+"))

    dirs, moving = {}, []
    for name in sorted(set(packages.values())):
        ident = [[i, sources[i], closure(i)] for i in sorted(packages)
                 if packages[i] == name]
        if all(registry(source) and all(registry(s) for _, s in deps)
               for _, source, deps in ident):
            dirs[name] = name
        else:
            dirs[name] = name + "-" + hashlib.sha256(
                json.dumps(ident).encode()).hexdigest()[:16]
            moving.append(dirs[name])
    variant = hashlib.sha256(json.dumps(moving).encode()).hexdigest()[:8] if moving else ""
    # Registry source directory -> its packages' (directory name, pool
    # directory), for finding out how Cargo names that registry in trimmed paths.
    registries = {}
    for package in meta["packages"]:
        if registry(package["source"]) and package["id"] in packages:
            root = Path(package["manifest_path"]).parent
            registries.setdefault(str(root.parent), []).append(
                (root.name, dirs[package["name"]]))
    facts = dict(facts, registries=registries)
    return (key, packages, flags, policy, dirs, variant, facts,
            Path(meta["target_directory"]), targets)


def debugger_files(tree, workspace, facts, units):
    """Write command files that let a debugger started anywhere find the
    sources behind trimmed paths, and return their directory. Use them with
    `lldb -s FILE` or `gdb -x FILE`. Started in the workspace root, a
    debugger finds local sources without them.

    Trimmed debug info names local files relative to the workspace root and
    the standard library under /rustc/COMMIT. Registry and git files it
    names in one of two ways, depending on the Cargo version: relative to
    Cargo's directory of registry sources or git checkouts, or as
    /cargo/registry/HASH/PACKAGE and /cargo/git/HASH/REVISION. The git hash
    is the one in the checkout's directory name. The registry hash is
    Cargo's own, so it is read from a pooled library of that registry."""
    home = Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo")
    sources = sorted(p for kind in ("registry/src", "git/checkouts")
                     for p in (home / kind).glob("*") if p.is_dir())
    maps = [(p.name, p) for p in sources]
    maps += [("/cargo/git/" + p.name.rsplit("-", 1)[-1], p)
             for p in sorted((home / "git" / "checkouts").glob("*")) if p.is_dir()]
    out = tree / "debugger"
    out.mkdir(exist_ok=True)
    try:
        hashes = json.loads((out / "registries.json").read_text())
    except (FileNotFoundError, ValueError):
        hashes = {}
    for source, members in sorted(facts["registries"].items()):
        for name, directory in members if source not in hashes else ():
            library = next((units / directory).rglob("*.rmeta"), None)
            found = library and re.search(
                rb"/cargo/registry/([0-9a-f]+)/" + re.escape(name.encode()),
                library.read_bytes())
            if found:
                hashes[source] = found.group(1).decode()
                (out / "registries.json").write_text(json.dumps(hashes))
            if library:
                break  # one library tells: this Cargo writes such paths or not
    maps += [("/cargo/registry/" + value, Path(source))
             for source, value in sorted(hashes.items())]
    commit = next((line.split(": ", 1)[1] for line in facts["compiler"].splitlines()
                   if line.startswith("commit-hash: ")), None)
    sysroot = facts["sysroot"]
    std = Path(sysroot) / "lib" / "rustlib" / "src" / "rust"
    lldb = ['settings append target.source-map "." "%s"' % workspace]
    lldb += ['settings append target.source-map "%s" "%s"' % pair for pair in maps]
    gdb = ['directory "%s"' % workspace]
    gdb += ['set substitute-path "%s" "%s"' % pair for pair in maps]
    if commit and sysroot and std.is_dir():
        lldb.append('settings append target.source-map "/rustc/%s" "%s"' % (commit, std))
        gdb.append('set substitute-path "/rustc/%s" "%s"' % (commit, std))
    for name, lines in (("lldbinit", lldb), ("gdbinit", gdb)):
        text = "\n".join(lines) + "\n"
        if not (out / name).is_file() or (out / name).read_text() != text:
            (out / name).write_text(text)
    return out


# ----------------------------------------------------------- running cargo

def repair_views(root, key_id, pool):
    """Point every dangling link in any worktree's view of this pool at the
    current generation. Dependency information inside the pool names files
    through the view of whichever worktree compiled the unit, so a view must
    keep resolving for as long as the pool exists, even when its worktree is
    idle, evicted or deleted.

    A link that names a generation directly belongs to a writer. It is stale
    if nobody holds that generation's lease any more: the writer has
    published and moved on, or died."""
    free = {}
    for link in [*root.glob("private/*/views/%s*/*/build/*" % key_id),
                 *root.glob("private/*/views/%s*/*/*/build/*" % key_id)]:
        if not link.is_symlink():
            continue
        dest = Path(os.readlink(link))
        gen = dest.parent.parent.name
        if gen == "current":
            continue
        if gen not in free:
            with flock(pool / "leases" / gen, blocking=False) as idle:
                free[gen] = idle
            if free[gen] and not (pool / gen).exists():
                (pool / "leases" / gen).unlink(missing_ok=True)
        if free[gen]:
            relink(link, pool / "current" / "units" / dest.name)


def relink(link, dest):
    tmp = link.with_name(".link-" + uuid.uuid4().hex)
    tmp.symlink_to(dest, target_is_directory=True)
    os.replace(tmp, link)


def point_view(view, slots, dirs, units, create):
    """Link the directories Cargo will use for external packages into the
    pool. A slot is where Cargo keeps one kind of build: PROFILE for the
    host, TARGET/PROFILE for another target. All slots share a package's
    pool directory; Cargo's unit hash keeps their units apart."""
    for slot in slots:
        layout = view / slot / "build"
        layout.mkdir(parents=True, exist_ok=True)
        for name, directory in dirs.items():
            dest = units / directory
            if create:
                dest.mkdir(exist_ok=True)
            link = layout / name
            if link.exists() and not link.is_symlink():
                raise Unsupported("unexpected directory in private build view")
            if not link.is_symlink() or os.readlink(link) != str(dest):
                relink(link, dest)


def run_cargo(cargo, flags, policy, command, project, view, target, pool, packages,
              fmt=None, tentative=False, prelude=False):
    """Run the command. Return a dict with what Cargo reported.

    fmt is the JSON message format the caller asked for: Cargo's messages
    then go to standard output as they are instead of being shown as text.
    A tentative run is a reader's: if it ends because the pool lacks a unit,
    a writer repeats it, so Cargo's own error about the read-only pool and
    the JSON messages of the unfinished build are held back and dropped.
    A prelude is a writer's build ahead of a reader that runs the tests or
    the program: what it has to say about local code the reader says again,
    so it is shown only if the build fails."""
    # Arguments, not environment variables: a Cargo that the tests or the
    # program start must not inherit these directories.
    # The flags follow the subcommand: `cargo clippy` hands on to the Cargo
    # it starts only what comes after its name.
    own = command[1:command.index("--")] if "--" in command else command[1:]
    # Cargo refuses an argument it is given twice.
    locked = [] if {"--locked", "--frozen"} & set(own) else ["--locked"]
    wire = "json-diagnostic-short" if fmt == "short" else fmt or "json"
    fmt = None if fmt == "short" else fmt  # shown as text, like the usual one
    cmd = [cargo, command[0], *flags, *locked, "--message-format=" + wire,
           "--target-dir", str(target),
           "--config", "build.build-dir=" + json.dumps(str(view)),
           *(arg for setting in policy for arg in ("--config", setting)),
           *command[1:]]
    env, held, late = dict(os.environ), [], []
    pending = [] if (tentative or prelude) and fmt else None
    if sys.stderr.isatty():
        env.setdefault("CARGO_TERM_COLOR", "always")
        if not tentative:  # Cargo writes to a pipe here and would drop its bar
            env.setdefault("CARGO_TERM_PROGRESS_WHEN", "always")
            env.setdefault("CARGO_TERM_PROGRESS_WIDTH",
                           str(shutil.get_terminal_size().columns))
    tail = []  # the end of what Cargo itself said, for the log if it fails

    def errors(stream):
        if tentative:
            for line in stream:
                if held or line.startswith(b"error"):
                    held.append(line.decode(errors="replace"))
                else:
                    sys.stderr.buffer.write(line)
                    sys.stderr.flush()
            return
        while True:  # as it comes, so that the progress bar moves
            data = os.read(stream.fileno(), 65536)
            if not data:
                break
            sys.stderr.buffer.write(data)
            sys.stderr.flush()
            tail.append(data)
            del tail[:-64]

    def emit(line):
        if pending is None:
            sys.stdout.write(line)
            sys.stdout.flush()
        else:
            pending.append(line)
    seen = fresh = local = local_fresh = 0

    def unit_of(path):
        """Return "directory/hash" if the path is inside a generation of the
        pool, whichever generation `current` named when Cargo resolved it."""
        path = Path(path).resolve()
        if pool not in path.parents:
            return None
        parts = path.relative_to(pool).parts  # generation, "units", dir, hash, ...
        return "/".join(parts[2:4]) if len(parts) > 3 and parts[1] == "units" else None
    complete, finished, local_error, misplaced = set(), None, False, False
    foreign = []  # errors the compiler reported in packages of the pool
    with subprocess.Popen(cmd, cwd=project, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as proc:
        reader = threading.Thread(target=errors, args=(proc.stderr,))
        reader.start()
        for line in io.TextIOWrapper(proc.stdout, errors="replace"):
            msg = None
            if line.startswith('{"reason":'):
                try:
                    msg = json.loads(line)
                except ValueError:
                    pass
            if msg is None:  # output of the program or the tests
                sys.stdout.write(line)
                sys.stdout.flush()
                continue
            reason = msg["reason"]
            shared = msg.get("package_id") in packages
            if fmt:
                emit(line)
            if reason == "compiler-message":
                if prelude:
                    late.append(msg["message"].get("rendered") or "")
                elif not fmt:
                    sys.stderr.write(msg["message"].get("rendered") or "")
                if msg["message"].get("level") == "error":
                    if shared:
                        foreign.append("%s: error: %s" % (
                            packages[msg["package_id"]], msg["message"].get("message")))
                    else:
                        local_error = True
            elif reason == "build-finished":
                finished = msg["success"]
                if pending is not None and not prelude and (finished or local_error):
                    sys.stdout.write("".join(pending))  # this run is the final one
                    sys.stdout.flush()
                    pending = None
            elif reason == "build-script-executed":
                unit = unit_of(msg["out_dir"])
                if shared and unit:
                    complete.add(unit)
            elif reason == "compiler-artifact":
                for filename in msg["filenames"]:
                    unit = unit_of(filename)
                    if shared != bool(unit):
                        misplaced = True
                    elif shared:
                        complete.add(unit)
                if shared:
                    seen += 1
                    fresh += int(msg["fresh"])
                    checkpoint("unit")
                else:
                    local += 1
                    local_fresh += int(msg["fresh"])
        code = proc.wait()
        reader.join()
    if finished or local_error:  # otherwise a writer repeats the command
        sys.stderr.write("".join(held))
    if prelude and not finished:  # no reader follows
        if not fmt:
            sys.stderr.write("".join(late))
        sys.stdout.write("".join(pending or []))
        sys.stdout.flush()
    said = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", b"".join(tail).decode(errors="replace"))
    said = [line.rsplit("\r", 1)[-1] for line in said.splitlines()]
    first = next((i for i, line in enumerate(said) if line.startswith("error")), len(said))
    return {"code": code, "built": finished, "local_error": local_error,
            "said": (foreign + said[first:])[:12],
            "misplaced": misplaced, "external": seen, "fresh": fresh,
            "local": local, "local_fresh": local_fresh,
            "complete": complete}


# -------------------------------------------------------------- generations

def read_manifest(gen):
    return json.loads((gen / "manifest.json").read_text())


def seed(new_units, old, units):
    """Hard-link the given units of the old generation into the new one."""
    old_units = old / "units"
    for unit in units:
        for directory, _, files in os.walk(old_units / unit):
            rel = Path(directory).relative_to(old_units)
            (new_units / rel).mkdir(parents=True, exist_ok=True)
            for name in files:
                os.link(Path(directory) / name, new_units / rel / name)


def seal(gen, key, complete, old, old_manifest):
    """Drop incomplete units, record digests, make the generation read-only."""
    units = gen / "units"
    for package in units.iterdir():
        for unit in package.iterdir():
            if unit.is_dir() and package.name + "/" + unit.name not in complete:
                shutil.rmtree(unit)
    files = {}
    for path in sorted(units.rglob("*")):
        if path.is_symlink():
            raise Unsupported("links inside external artifacts")
        if not path.is_file():
            continue
        rel = str(path.relative_to(units))
        known = old_manifest["files"].get(rel) if old_manifest else None
        if known and os.path.samestat(path.stat(), (old / "units" / rel).stat()):
            files[rel] = known  # same inode as the sealed, read-only original
        else:
            files[rel] = digest(path)
    manifest = {"key": key, "units": sorted(complete), "files": files}
    (gen / "manifest.json").write_text(json.dumps(manifest, sort_keys=True))
    for path in list(gen.rglob("*")) + [gen]:
        path.chmod(path.stat().st_mode & ~0o222)


def pin(pool):
    """Take a shared lease on the current generation. Return (path, stack)."""
    current = pool / "current"
    for _ in range(100):
        if not current.is_symlink():
            return None, None
        gen = pool / os.readlink(current)
        lease = flock(pool / "leases" / gen.name, shared=True)
        lease.__enter__()
        if (gen / "manifest.json").is_file():
            return gen, lease
        lease.__exit__(None, None, None)
    raise Unsupported("could not pin a generation")


@contextmanager
def sibling(pools, pool, key):
    """Yield (generation, manifest) of another pool that differs from
    this one only in policy, pinned against collection and eviction, or
    (None, None). Its units for unchanged packages are the same units."""
    base = dict(key, policy=None)
    for other in sorted(pools.iterdir()):
        if other == pool or not (other / "current").is_symlink():
            continue
        with flock(other / "use.lock", shared=True, blocking=False) as held:
            gen, lease = pin(other) if held else (None, None)
            if gen is None:
                continue
            try:
                manifest = read_manifest(gen)
                if dict(manifest["key"], policy=None) == base:
                    yield gen, manifest
                    return
            finally:
                lease.__exit__(None, None, None)
    yield None, None


def touch(pool, units, now):
    """Record that these units were used by the invocation that started at
    `now`, for eviction. All units of one invocation get the same time: a
    unit is then never older than a unit that depends on it, so evicting
    everything up to some time never leaves a unit without its dependency.
    (Cargo would rebuild the dependency and then want to rewrite the unit
    that was kept, which is sealed.)"""
    used = pool / "used"
    used.mkdir(exist_ok=True)
    for unit in units:
        with (used / unit.replace("/", "@")).open("a"):
            pass
        os.utime(used / unit.replace("/", "@"), ns=(now, now))


def shrink(pool, drop):
    """Publish a generation without the given units, or delete the pool if
    none would remain. The caller holds the use lock exclusively, so nobody
    is reading, and the writer lock."""
    old = pool / os.readlink(pool / "current")
    manifest = read_manifest(old)
    keep = sorted(set(manifest["units"]) - set(drop))
    if not keep:
        remove_tree(pool)
        return
    gen = pool / ("generation-" + uuid.uuid4().hex)
    with flock(pool / "leases" / gen.name, shared=True):
        try:
            (gen / "units").mkdir(parents=True)
            seed(gen / "units", old, keep)
            seal(gen, manifest["key"], set(keep), old, manifest)
            tmp = pool / (".next-" + gen.name)
            tmp.symlink_to(gen.name, target_is_directory=True)
            os.replace(tmp, pool / "current")
        except BaseException:
            remove_tree(gen)
            raise
    for unit in drop:
        (pool / "used" / unit.replace("/", "@")).unlink(missing_ok=True)
    collect(pool)


def collect(pool):
    """Delete generations that are neither current nor leased. Caller holds
    the writer lock, so no generation is being written."""
    current = pool / "current"
    keep = os.readlink(current) if current.is_symlink() else None
    removed = 0
    for gen in pool.glob("generation-*"):
        if gen.name == keep:
            continue
        with flock(pool / "leases" / gen.name, blocking=False) as free:
            if free:
                remove_tree(gen)
                (pool / "leases" / gen.name).unlink(missing_ok=True)
                removed += 1
    return removed


def tree_dir(root, workspace):
    return root / "private" / hashlib.sha256(os.fsencode(workspace)).hexdigest()[:16]


def workspace_root(cargo, project):
    """The directory of the workspace the project directory is in, or None.
    A worktree has one private directory, wherever in it Cargo is started."""
    found = subprocess.run(
        [cargo, "locate-project", "--workspace", "--message-format", "plain"],
        cwd=project, capture_output=True, text=True)
    return Path(found.stdout.strip()).parent if found.returncode == 0 else None


def stamp(path):
    try:
        return path.stat().st_mtime_ns
    except FileNotFoundError:
        return 0


def enforce_quota(root, max_bytes, idle_days=None, since=0, missing_days=1.0):
    """Delete the private directories of worktrees that cannot be found and
    were last built more than missing_days ago, and the incremental caches
    of worktrees idle for more than idle_days. A worktree that cannot be
    found is not necessarily deleted: a container sees only the worktree it
    was started for. Under a quota the ones not found go first.
    Then, until the pool root and the target directories of the worktrees
    built through it are under quota together, evict what is idle, least
    recently used first, in two rounds: the incremental caches of worktrees,
    which cost nothing until that worktree's next edit, and then single
    units of pools and whole private directories alike. Everything evicted
    can be rebuilt. The caller holds the lock of its own private directory;
    units used since `since` (the start of this invocation) are kept, units
    last used by the same invocation go together (see touch), and a pool is
    only touched while no invocation is using it."""
    evicted = []

    def drop_incremental(tree):
        with flock(tree / "build.lock", blocking=False) as idle:
            caches = [*tree.glob("views/*/*/incremental"),
                      *tree.glob("views/*/*/*/incremental"),
                      *tree.glob("fallback/*/incremental")] if idle else []
            for cache in caches:
                remove_tree(cache)
            if caches:
                evicted.append("private/" + tree.name + "/incremental")

    def evict(victim, lock):
        with flock(victim / lock, blocking=False) as idle:
            if idle:
                strip(victim)
                evicted.append(victim.parent.name + "/" + victim.name)

    def discard(path):
        if path.is_dir() and not path.is_symlink():
            remove_tree(path)
        else:
            path.unlink(missing_ok=True)

    def in_use(tree, target):
        """A plain Cargo may be building or testing there, with the tool
        switched off or from inside a container: it takes none of the tool's
        locks. If something wrote to the directory within the hour, and
        after the tool's last command in this worktree ended, it stays."""
        try:
            newest = (tree / "ended").stat().st_mtime + 2
        except OSError:
            newest = 0
        newest, ended = 0, newest
        for path in (target, *target.glob("*"), *target.glob("*/*")):
            try:
                newest = max(newest, path.lstat().st_mtime)
            except OSError:
                pass
        return newest > max(ended, time.time() - 3600)

    def strip(tree):
        """Empty a private directory but keep the links of its views: units
        this worktree compiled are found through them (see repair_views).
        The worktree's target directory goes too, as `cargo clean` would
        delete it."""
        target = artifacts(tree)
        if target and not in_use(tree, target):
            shutil.rmtree(target, ignore_errors=True)
        for child in tree.iterdir():
            if child.name != "views":
                discard(child)
        def prune(directory):
            for child in directory.iterdir():
                if child.is_symlink() and directory.name == "build":
                    continue
                if directory.name != "build" and child.is_dir() and not child.is_symlink() \
                        and (child.name == "build" or (child / "build").is_dir()
                             or any(child.glob("*/build"))):
                    prune(child)
                else:
                    discard(child)

        for view in tree.glob("views/*"):
            prune(view)

    def sweep():
        """Drop views of pools that are gone, then private directories that
        have neither a worktree nor a view left."""
        for tree in entries("private"):
            with flock(tree / "build.lock", blocking=False) as idle:
                if not idle:
                    continue
                for view in tree.glob("views/*"):
                    if not (root / "pools" / view.name.split("-")[0]).exists():
                        remove_tree(view)
                if not (tree / "project").exists() and not any(tree.glob("views/*")):
                    remove_tree(tree)

    def entries(kind):
        parent = root / kind
        return [p for p in parent.iterdir()
                if p.is_dir() and not p.name.startswith(".")] if parent.is_dir() else []

    missing = []
    for tree in entries("private"):
        try:
            gone = not Path((tree / "project").read_text()).is_dir()
        except FileNotFoundError:
            continue  # being set up by another invocation
        if gone:
            missing.append(tree)
    missing.sort(key=lambda p: stamp(p / "project"))
    for tree in missing:
        if time.time() - stamp(tree / "project") / 1e9 > missing_days * 86400:
            evict(tree, "build.lock")
    trees = sorted((p for p in entries("private") if (p / "project").exists()),
                   key=lambda p: stamp(p / "project"))
    if idle_days is not None:
        for tree in trees:
            if time.time() - stamp(tree / "project") / 1e9 > idle_days * 86400:
                drop_incremental(tree)
    if max_bytes:
        for tree in missing:
            if managed_bytes(root) <= max_bytes:
                break
            if (tree / "project").exists():
                evict(tree, "build.lock")
        trees = [p for p in trees if (p / "project").exists()]
        for tree in trees:
            if managed_bytes(root) <= max_bytes:
                break
            drop_incremental(tree)
        candidates = [(stamp(p / "project"), str(p), p, None) for p in trees]
        sizes = {}
        for pool in entries("pools"):
            if not (pool / "current").is_symlink():
                with flock(pool / "use.lock", blocking=False) as idle:
                    if idle:  # nothing was ever published here
                        remove_tree(pool)
                continue
            try:
                units = read_manifest(pool / "current")["units"]
            except (FileNotFoundError, ValueError):
                continue
            for unit in units:
                used = stamp(pool / "used" / unit.replace("/", "@"))
                if used < since:
                    candidates.append((used, unit, pool, unit))
        need, drops = managed_bytes(root) - max_bytes, {}
        last = None
        for used, _, victim, unit in sorted(candidates):
            if need <= 0 and not (unit and used == last):
                break
            if unit is None:
                if victim.is_dir():
                    evict(victim, "build.lock")
                    need = managed_bytes(root) - max_bytes - sum(sizes.values())
            else:
                # An estimate: the bytes come back once the generation that
                # holds the unit is deleted.
                sizes[victim, unit] = tree_bytes(victim / "current" / "units" / unit)
                need -= sizes[victim, unit]
                drops.setdefault(victim, []).append(unit)
                last = used
        for pool, drop in drops.items():
            with flock(pool / "use.lock", blocking=False) as idle, \
                    flock(pool / "writer.lock", blocking=False) as free:
                if not (idle and free and (pool / "current").is_symlink()):
                    continue
                shrink(pool, drop)
                evicted.append("pools/" + pool.name + ("/units" if pool.exists() else ""))
        if managed_bytes(root) > max_bytes:
            log("over quota; everything that remains is in use")
    sweep()
    return evicted


@contextmanager
def hold(directory, name, shared=False, waiting=None):
    """Lock a directory that eviction may delete while we wait for it."""
    mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
    while True:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        with path.open("a") as handle:
            try:
                fcntl.flock(handle, mode | (fcntl.LOCK_NB if waiting else 0))
            except BlockingIOError:
                log(waiting)
                said, waiting, since = waiting, None, time.time()
                fcntl.flock(handle, mode)
                WAITED[said] = WAITED.get(said, 0) + time.time() - since
            try:
                same = os.path.samestat(os.fstat(handle.fileno()), path.stat())
            except FileNotFoundError:
                same = False
            if same:  # otherwise it was evicted while we waited
                yield
                return


# -------------------------------------------------------------------- main

def pooled(root, project, workspace, cargo, command, refresh, max_bytes, debug_deps,
           idle_days, missing_days=1.0):
    own = command[1:command.index("--")] if "--" in command else command[1:]
    command, profile, profile_dir, targets, fmt = split_command(command)
    if os.geteuid() == 0:
        raise Unsupported("root ignores read-only permissions")
    key, packages, flags, policy, dirs, variant, facts, target, targets = inputs(
        cargo, project, workspace, debug_deps, root, profile, targets,
        None if {"--locked", "--frozen"} & set(own) else [a for a in own if a == "--offline"])
    slots = [profile_dir, *(name + "/" + profile_dir for name in targets)]
    key_id = hashlib.sha256(
        json.dumps(key, sort_keys=True).encode()).hexdigest()[:16]
    pools = root / "pools"
    pool = pools / key_id
    tree = tree_dir(root, workspace)
    # Intermediate files go to the private directory; the finished programs
    # stay where plain Cargo puts them, normally ./target in the worktree.
    view = tree / "views" / (key_id + ("-" + variant if variant else ""))
    report = {"pool": key_id, "target": str(target), "private": str(tree)}

    # A writer only builds. Tests and programs run afterwards, as a reader:
    # they can take hours, and nobody else can add to the pool meanwhile.
    own_args = command[1:command.index("--")] if "--" in command else command[1:]
    build_only = {"run": ["build", *own_args],
                  "test": ["test", "--no-run", *own_args]}.get(command[0])
    if {"--no-run", "--doc"} & set(own_args):  # Cargo takes only one of them
        build_only = None
    wrote = []

    def attempt(units, writer):
        point_view(view, slots, dirs, units, writer)
        return run_cargo(cargo, flags, policy, build_only if writer and build_only else command,
                         project, view, target, pool, packages, fmt, not writer,
                         bool(writer and build_only))

    def finish(result, role, gen):
        report["debugger"] = str(debugger_files(tree, workspace, facts, gen / "units"))
        report.update(role=role, generation=gen.name, code=result["code"],
                      external=result["external"], fresh=result["fresh"],
                      local=result["local"], local_fresh=result["local_fresh"])
        return report

    def publish(old, old_manifest):
        gen = pool / ("generation-" + uuid.uuid4().hex)
        with flock(pool / "leases" / gen.name, shared=True):
            units = gen / "units"
            units.mkdir(parents=True)
            try:
                with sibling(pools, pool, key) if not (old or refresh) else (
                        nullcontext((None, None))) as (other, other_manifest):
                    if old:
                        seed(units, old, old_manifest["units"])
                    elif other:
                        seed(units, other, [u for u in other_manifest["units"]
                                            if u.split("/")[0] in set(dirs.values())])
                        report["seeded_from"] = other.parent.name
                    result = attempt(units, True)
                    touch(pool, result["complete"], started)
                    if result["misplaced"]:
                        raise Unsupported("unexpected Cargo output layout")
                    # Cargo exited by itself, so every unit it reported is
                    # whole, even if a later unit or local code failed. Units
                    # seeded from a sibling are kept only if Cargo used them.
                    complete = result["complete"] | set(
                        old_manifest["units"] if old_manifest else ())
                    checkpoint("before-seal")
                    seal(gen, key, complete, old or other,
                         old_manifest or other_manifest)
                tmp = pool / (".next-" + gen.name)
                tmp.symlink_to(gen.name, target_is_directory=True)
                checkpoint("before-switch")
                os.replace(tmp, pool / "current")
                point_view(view, slots, dirs, latest, False)
            except BaseException:
                remove_tree(gen)
                raise
        return result, gen

    latest = pool / "current" / "units"  # readers link through `current`

    def current_name():
        link = pool / "current"
        return os.readlink(link) if link.is_symlink() else None

    started = None
    with hold(tree, "build.lock", waiting=SAME_TREE), ExitStack() as using:
        using.enter_context(hold(pool, "use.lock", shared=True))
        # The start of this invocation, as this file system stores times.
        os.utime(tree / "build.lock")
        started = stamp(tree / "build.lock")
        (tree / "project").write_text(str(workspace))
        (tree / "artifacts").write_text(str(target))
        repair_views(root, key_id, pool)
        for other in (tree / "views").glob("*"):
            if not (pools / other.name.split("-")[0]).exists():
                shutil.rmtree(other, ignore_errors=True)
        try:
            for _ in range(5):
                tried = None
                gen, lease = (None, None) if refresh else pin(pool)
                if gen is not None:
                    try:
                        result = attempt(latest, False)
                        touch(pool, result["complete"], started)
                    finally:
                        lease.__exit__(None, None, None)
                    if result["misplaced"]:
                        raise Unsupported("unexpected Cargo output layout")
                    if result["fresh"] != result["external"]:
                        raise Unsupported("a reader wrote into the pool")
                    if result["built"] or result["local_error"]:
                        if wrote:  # this invocation added to the pool first
                            result = dict(result, fresh=min(wrote[0], result["fresh"]))
                        return finish(result, "writer" if wrote else "reader", gen)
                    tried = gen.name
                    log("the pool lacks a unit this command needs; extending it")
                with flock(pool / "writer.lock", waiting="waiting for another worktree's "
                           "build that is adding to the pool"):
                    if not refresh and current_name() != tried:
                        continue  # another writer published meanwhile: read again
                    old = pool / tried if tried else None
                    result, gen = publish(old, read_manifest(old) if old else None)
                    if old and not (result["built"] or result["local_error"]):
                        # Cargo may have found a unit of the pool out of date,
                        # a build script that reads the environment for one,
                        # and cannot rebuild it over sealed files. Once more
                        # with only the units it reported as they are.
                        log("a unit of the pool may be out of date; rebuilding what "
                            "Cargo did not confirm")
                        was = read_manifest(gen)
                        result, gen = publish(gen, dict(was, units=[
                            u for u in was["units"] if u in result["complete"]]))
                    report["collected"] = collect(pool)
                if not (result["built"] or result["local_error"]):
                    failed = Unsupported("the build failed outside local code")
                    failed.detail = result["said"]
                    raise failed
                if build_only and result["built"]:
                    wrote.append(result["fresh"])
                    continue  # now run it, without the writer's lock
                return finish(result, "writer", gen)
            raise Unsupported("the pool kept changing")
        finally:
            with flock(pool / "writer.lock", blocking=False) as free:
                if free:
                    collect(pool)
            repair_views(root, key_id, pool)
            (tree / "ended").write_text("")  # see in_use
            using.close()  # eviction needs pools that nobody is using
            report["evicted"] = enforce_quota(root, max_bytes, idle_days, started,
                                              missing_days)


def private(root, project, workspace, cargo, command):
    tree = tree_dir(root, workspace)
    command = list(command or ["build"])
    found = subprocess.run([cargo, "metadata", "--no-deps", "--format-version=1"],
                           cwd=project, capture_output=True, text=True)
    with hold(tree, "build.lock", waiting=SAME_TREE):
        (tree / "project").write_text(str(workspace))
        if found.returncode == 0:
            (tree / "artifacts").write_text(json.loads(found.stdout)["target_directory"])
        if any(arg.startswith(("--target-dir", "--manifest-path")) for arg in command):
            code = subprocess.call([cargo, *command], cwd=project)  # as asked
        else:
            code = subprocess.call(
                [cargo, command[0], "--config",
                 "build.build-dir=" + json.dumps(str(tree / "fallback")), *command[1:]],
                cwd=project)
        (tree / "ended").write_text("")
    return {"role": "private", "code": code, "private": str(tree)}


def run(root, project, command, refresh=False, max_bytes=0, debug_deps="",
        idle_days=None, missing_days=1.0):
    root, project = Path(root).resolve(), Path(project).resolve()
    cargo = os.environ.get("CARGO", "cargo")
    started = time.time()
    workspace = workspace_root(cargo, project)
    if workspace is None:  # not a Cargo project: let Cargo say so
        code = subprocess.call([cargo, *(command or ["build"])], cwd=project)
        return {"role": "plain", "code": code}
    try:
        report = pooled(root, project, workspace, cargo, command, refresh, max_bytes,
                        debug_deps, idle_days, missing_days)
    except Unsupported as reason:
        log("private build (" + str(reason) + ")")
        report = dict(private(root, project, workspace, cargo, command),
                      reason=str(reason))
        if getattr(reason, "detail", None):  # what Cargo said when it failed
            report["detail"] = reason.detail
    # One line per invocation, for counting fallbacks over a period of use.
    entry = {k: report[k] for k in ("role", "reason", "detail", "code", "external", "fresh",
                                    "local", "local_fresh", "pool") if k in report}
    entry.update(time=round(started), seconds=round(time.time() - started, 3),
                 command=(command or ["build"])[0], tree=tree_dir(root, workspace).name)
    if report.get("evicted"):
        entry["evicted"] = len(report["evicted"])
    if WAITED:  # seconds, by what was waited for
        entry["waited"] = {("worktree" if text == SAME_TREE else "pool"): round(seconds, 3)
                           for text, seconds in WAITED.items()}
    with (root / "log.jsonl").open("a") as stream:
        stream.write(json.dumps(entry, sort_keys=True) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(
        description="Run a Cargo command against a shared pool of external dependencies.",
        usage="%(prog)s POOL PROJECT [options] -- CARGO_SUBCOMMAND [ARGS...]")
    parser.add_argument("pool", type=Path)
    parser.add_argument("project", type=Path)
    parser.add_argument("--refresh", action="store_true",
                        help="rebuild the pool from nothing")
    parser.add_argument("--max-bytes", type=int,
                        default=int(os.environ.get("SKIFF_POOL_MAX_BYTES", "0")),
                        help="evict idle pools and private directories above this size")
    idle = os.environ.get("SKIFF_POOL_INCREMENTAL_IDLE_DAYS")
    parser.add_argument("--incremental-idle-days", type=float, metavar="DAYS",
                        default=float(idle) if idle else None,
                        help="delete the incremental caches of worktrees "
                             "not built for this long")
    parser.add_argument("--missing-days", type=float, metavar="DAYS",
                        default=float(os.environ.get("SKIFF_POOL_MISSING_DAYS", "1")),
                        help="empty the private directory of a worktree that cannot "
                             "be found once it was last built this long ago")
    parser.add_argument("--debug-deps", metavar="all|NAME,...",
                        default=os.environ.get("SKIFF_POOL_DEBUG_DEPS", ""),
                        help="build these external packages with debug info")
    parser.add_argument("--report", type=Path, help="write a JSON report here")
    argv = sys.argv[1:]
    cut = argv.index("--") if "--" in argv else len(argv)
    args, command = parser.parse_args(argv[:cut]), argv[cut + 1:]
    report = run(args.pool, args.project, command, args.refresh, args.max_bytes,
                 args.debug_deps, args.incremental_idle_days, args.missing_days)
    if args.report:
        args.report.write_text(json.dumps(report, sort_keys=True))
    log(" ".join(k + "=" + str(report[k]) for k in
                 ("role", "external", "fresh", "reason") if k in report))
    sys.exit(report["code"])


if __name__ == "__main__":
    main()
