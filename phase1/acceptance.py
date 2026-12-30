#!/usr/bin/env python3
"""Acceptance run for skiff_pool.py on a generated fixture.

Run as an ordinary user (not root), with a Cargo that has the per-unit build
layout: a nightly, or a stable Cargo with RUSTC_BOOTSTRAP=1 for testing only.
Everything is created under a new directory in $TMPDIR or /tmp.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import skiff_pool  # noqa: E402

TOOL = Path(__file__).resolve().with_name("skiff_pool.py")
# The checks start the forwarder themselves. One that is switched on or off
# where this script is started must not reach them.
for name in ("SKIFF_POOL_OFF", "SKIFF_POOL_ACTIVE", "SKIFF_POOL_ROOT", "SKIFF_POOL_MAX_BYTES",
             "SKIFF_POOL_INCREMENTAL_IDLE_DAYS", "SKIFF_REAL_CARGO"):
    os.environ.pop(name, None)
os.environ["PATH"] = os.pathsep.join(
    d for d in os.environ.get("PATH", "").split(os.pathsep)
    if Path(d or ".").resolve() != TOOL.parent / "shim")
if os.environ.pop("SKIFF_POOL_BOOTSTRAP", None) == "1":
    os.environ["RUSTC_BOOTSTRAP"] = "1"
CARGO = os.environ.get("CARGO", "cargo")
PACKAGE = '[package]\nname="%s"\nversion="0.1.0"\nedition="2021"\n'


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True)


def commit(root):
    git(root, "add", ".")
    git(root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")


def write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def external(root, name, value):
    dep = root / name
    write(dep, "Cargo.toml", PACKAGE % name)
    # Like many real packages, the library includes a file its build script
    # generates, so its dependency information names a path in the build
    # directory of whichever worktree compiled it.
    write(dep, "src/lib.rs", 'include!(concat!(env!("OUT_DIR"), "/generated.rs"));\n'
          "pub fn base() -> u32 { %s_echo(GENERATED) }\n"
          "#[inline(never)] pub fn %s_echo(value: u32) -> u32 { value }\n"
          % (name[-3:], name[-3:]))
    write(dep, "build.rs", 'fn main() { println!("cargo:rerun-if-changed=build.rs");\n'
          ' println!("cargo:rerun-if-env-changed=FIXTURE_FAIL");\n'
          ' if std::env::var("FIXTURE_FAIL").as_deref() == Ok("1") { panic!("asked to fail"); }\n'
          ' let out = std::env::var("OUT_DIR").unwrap();\n'
          ' std::fs::write(out + "/generated.rs", "pub const GENERATED: u32 = %d;").unwrap(); }\n'
          % value)
    git(dep, "init", "-q")
    commit(dep)
    return dep.as_uri()


def fixture(root):
    ext, dev = external(root, "fixture-ext", 40), external(root, "fixture-dev", 7)
    src = root / "source"
    write(src, "Cargo.toml", PACKAGE % "fixture-app"
          + '[dependencies]\nfixture-private={path="private"}\nfixture-ext={git="%s"}\n' % ext
          + '[dev-dependencies]\nfixture-dev={git="%s"}\n' % dev
          + '[profile.dev]\ndebug="full"\n')
    write(src, "private/Cargo.toml", PACKAGE % "fixture-private")
    offset(src, 0)
    write(src, "src/main.rs",
          'fn main() { println!("{}", fixture_ext::base() + fixture_private::offset()); }\n'
          "#[test] fn dev() { assert_eq!(fixture_dev::base(), 7); }\n")
    subprocess.run([CARGO, "generate-lockfile"], cwd=src, check=True)
    git(src, "init", "-q")
    commit(src)
    trees = [root / ("tree-%d" % i) for i in range(4)]
    for tree in trees:
        git(src, "worktree", "add", "-q", "--detach", str(tree), "HEAD")
    return trees


def offset(tree, value):
    write(tree, "private/src/lib.rs", "pub fn offset() -> u32 { shift(%s) }\n"
          "#[inline(never)] pub fn shift(amount: u32) -> u32 { amount }\n" % value)


def pool_run(pool, tree, *command, extra=(), hook=None, group=False):
    """With hook, the tool dies at that checkpoint: alone, which orphans a
    running Cargo, or with group=True together with Cargo and rustc."""
    report = tree.parent / (tree.name + ".report.json")
    report.unlink(missing_ok=True)
    args = [str(pool), str(tree), "--report", str(report), *extra, "--", *command]
    if hook:
        code = ("import os, sys, skiff_pool as s; sys.argv[1:] = %r; "
                "s.checkpoint = lambda n: n == %r and %s; s.main()"
                % (args, hook, "os.killpg(0, 9)" if group else "os._exit(9)"))
        cmd = [sys.executable, "-c", code]
    else:
        cmd = [sys.executable, str(TOOL), *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, start_new_session=True,
                          env=dict(os.environ, PYTHONPATH=str(TOOL.parent)))
    row = json.loads(report.read_text()) if report.exists() else {}
    row.update(exit=proc.returncode, stdout=proc.stdout, stderr=proc.stderr)
    return row


def inspect(tree, program, function, variable):
    """Stop the program in the function with a debugger started in the
    worktree root and return what it prints for the variable, or None if
    this machine has no debugger."""
    if shutil.which("lldb") and (sys.platform == "darwin" or not shutil.which("gdb")):
        cmd = ["lldb", "-b", "-o", "breakpoint set -n " + function.split("::")[-1], "-o", "run",
               "-o", "frame variable " + variable, str(program)]
    elif shutil.which("gdb"):
        cmd = ["gdb", "-q", "-batch", "-ex", "break " + function, "-ex", "run",
               "-ex", "print " + variable, str(program)]
    else:
        return None
    proc = subprocess.run(cmd, cwd=tree, capture_output=True, text=True, timeout=120)
    return proc.stdout + proc.stderr


def check(condition, text, rows=None):
    print(("ok   " if condition else "FAIL ") + text)
    if not condition:
        for row in rows if isinstance(rows, list) else [rows]:
            print(json.dumps(row, indent=1)[:3000])
        sys.exit(1)


def generations(pool):
    return sorted(p.name for p in (pool / "pools").glob("*/generation-*"))


def together(pool, trees, *command):
    with ThreadPoolExecutor(len(trees)) as executor:
        return list(executor.map(lambda tree: pool_run(pool, tree, *command), trees))


def main():
    root = Path(tempfile.mkdtemp(prefix="skiff-pool-",
                                 dir=os.environ.get("TMPDIR") or "/tmp")).resolve()
    os.environ["CARGO_HOME"] = str(root / "cargo-home")
    trees, pool = fixture(root), root / "pool"

    for name, offsets in (("cold", [0, 1, 2, 3]), ("hot", [0, 1, 2, 3]), ("swapped", [3, 2, 1, 0])):
        for tree, value in zip(trees, offsets):
            offset(tree, value)
        rows = together(pool, trees, "run")
        check([r["stdout"].strip() for r in rows] == [str(40 + v) for v in offsets],
              name + ": four concurrent trees each print their own value", rows)
        check(sum(r["role"] == "writer" for r in rows) == int(name == "cold"),
              name + ": one writer when cold, none afterwards", rows)
        check(all(r["fresh"] == r["external"] == 2 for r in rows if r["role"] == "reader"),
              name + ": readers compile no external unit", rows)
        check(len(generations(pool)) == 1, name + ": one generation on disk")

    first = generations(pool)
    row = pool_run(pool, trees[0], "test")
    check(row["exit"] == 0 and row["role"] == "writer" and "test dev ... ok" in row["stdout"],
          "a command that needs new units extends the pool", row)
    check(row["fresh"] == 2 and row["external"] > 2,
          "the extension reuses the units already pooled", row)
    check("os error" not in row["stderr"] and "extending" in row["stderr"],
          "and Cargo's error about the read-only pool is not shown", row)
    row = pool_run(pool, trees[0], "check", "--message-format=json")
    lines = [json.loads(line) for line in row["stdout"].splitlines()]
    check(row["exit"] == 0 and row["role"] == "writer"
          and [m["success"] for m in lines if m["reason"] == "build-finished"] == [True]
          and sum(m["reason"] == "compiler-artifact" for m in lines) == row["external"] + row["local"]
          and "os error" not in row["stderr"],
          "JSON messages asked for are handed on, once, also when the pool is extended", row)
    check(len(generations(pool)) == 1 and generations(pool) != first,
          "the superseded generations are deleted")
    rows = together(pool, trees[1:], "run")
    check(all(r["role"] == "reader" and r["local"] == r["local_fresh"] == 2 for r in rows),
          "the extension does not rebuild local code in the other trees", rows)
    rows = together(pool, trees[1:], "test")
    check(all(r["exit"] == 0 and r["role"] == "reader" for r in rows),
          "other trees then read the extended pool", rows)
    row = pool_run(pool, trees[0], "run")
    check(row["role"] == "reader" and row["stdout"].strip() == "43",
          "earlier commands still hit after the extension", row)

    before = generations(pool)
    offset(trees[1], "nonsense")
    row = pool_run(pool, trees[1], "build")
    check(row["exit"] != 0 and row["role"] == "reader" and "nonsense" in row["stderr"],
          "an error in local code is reported without touching the pool", row)
    write(trees[2], "src/main.rs", "fn main() { std::process::exit(3) }\n")
    row = pool_run(pool, trees[2], "run")
    check(row["exit"] == 3 and row["role"] == "reader",
          "a failing program is not mistaken for a cold pool", row)
    check(generations(pool) == before, "neither case created a generation")

    row = pool_run(pool, trees[0], "build", "--config=build.jobs=1")
    check(row["exit"] == 0 and row["role"] == "private",
          "unsupported arguments fall back to a private build", row)
    source = (trees[0] / "src/main.rs").read_text()
    write(trees[0], "src/main.rs", source + "fn unused_by_anyone() {}\n")
    row = pool_run(pool, trees[0], "build", "--message-format=short", "--locked")
    short = [line for line in row["stderr"].splitlines() if "unused_by_anyone" in line]
    check(row["exit"] == 0 and row["role"] == "reader"
          and len(short) == 1 and short[0].startswith("src/main.rs:")
          and "-->" not in row["stderr"],
          "--message-format=short and --locked are pooled, diagnostics in the short form",
          row)
    write(trees[0], "src/main.rs", source + "fn unused_by_no_one() {}\n")
    row = pool_run(pool, trees[0], "run", "--frozen", "--message-format", "human")
    check(row["exit"] == 0 and row["role"] == "reader" and "-->" in row["stderr"],
          "and so are --frozen and the usual format", row)
    write(trees[0], "src/main.rs", source)

    row = pool_run(pool, trees[0], "build", extra=["--refresh"], hook="before-switch")
    check(row["exit"] == 9 and before[0] in generations(pool) and len(generations(pool)) == 2,
          "a writer killed before the switch leaves the old generation current", row)
    row = pool_run(pool, trees[0], "run")
    check(row["exit"] == 0 and row["role"] == "reader" and generations(pool) == before,
          "the next run reads it and removes the orphan", row)

    for group in (False, True):
        how = "with Cargo" if group else "leaving Cargo running"
        row = pool_run(pool, trees[0], "build", extra=["--refresh"], hook="unit", group=group)
        check(row["exit"] in (9, -9) and before[0] in generations(pool),
              "a writer killed in mid-build, %s, leaves the old generation current" % how, row)
        rows = together(pool, [trees[0], trees[3]], "run")
        check([r["stdout"].strip() for r in rows] == ["43", "40"]
              and all(r["role"] == "reader" for r in rows),
              "both trees then read it and print their own value", rows)
        check(generations(pool) == before, "the unfinished generation is removed")

    lock = trees[3] / "Cargo.lock"
    lock.write_text(lock.read_text() + "\n")
    plain = pool_run(pool, trees[0], "run")["pool"]
    row = pool_run(pool, trees[3], "run")
    check(row["exit"] == 0 and row["role"] == "reader" and row.get("pool") == plain,
          "a lockfile that differs only in its text reads the same pool", row)
    everything = ["--debug-deps", "all"]
    row = pool_run(pool, trees[3], "run", extra=everything)
    other = pool / "pools" / row["pool"]
    check(row["exit"] == 0 and row["role"] == "writer" and row["pool"] != plain
          and len(generations(pool)) == 2,
          "another debug choice gets its own pool", row)
    units = skiff_pool.read_manifest(pool / "pools" / plain / "current")["units"]
    mine = Path(pool_run(pool, trees[0], "run")["target"]).parent
    caches = [c for kind in ("views/*", "fallback")
              for c in (pool / "private").glob("*/%s/*/incremental" % kind)
              if mine not in c.parents]
    # Incremental caches of idle worktrees go first; ask for one byte more.
    quota = skiff_pool.managed_bytes(pool) - sum(map(skiff_pool.tree_bytes, caches)) - 1
    row = pool_run(pool, trees[0], "run", extra=["--max-bytes", str(quota)])
    left = skiff_pool.read_manifest(pool / "pools" / plain / "current")["units"]
    early = row["evicted"]
    check(row["exit"] == 0 and row["role"] == "reader" and row["stdout"].strip() == "43"
          and "pools/%s/units" % plain in row["evicted"] and other.exists()
          and 0 < len(left) < len(units) and len(generations(pool)) == 2,
          "a quota slightly too small evicts the least recently used units of a pool, "
          "not the pool", row)
    row = pool_run(pool, trees[0], "run")
    check(row["role"] == "reader" and row["local"] == row["local_fresh"],
          "the command that just ran still finds every unit it needs", row)
    row = pool_run(pool, trees[0], "test")
    check(row["exit"] == 0 and row["role"] == "writer" and "test dev ... ok" in row["stdout"],
          "a command that needs an evicted unit builds it again", row)
    row = pool_run(pool, trees[3], "run", extra=everything + ["--max-bytes", "1"])
    check(row["exit"] == 0 and "pools/" + plain in row["evicted"]
          and not (pool / "pools" / plain).exists() and len(generations(pool)) == 1,
          "a quota of one byte evicts the idle pool, not the units just used", row)
    left = [p.name for p in (pool / "private").iterdir() if not p.name.startswith(".")]
    check(len(left) == 1 and sum(e.startswith("private/") and e.count("/") == 1
                               for e in early + row["evicted"]) == 3
          and Path(row["private"]).name == left[0],
          "and the private directories of the idle worktrees, not its own", row)
    programs = [(tree / "target" / "debug" / "fixture-app").exists() for tree in trees]
    check(programs == [False, False, False, True] and not (trees[0] / "target").exists(),
          "and their target directories, which the quota counts too", programs)
    row = pool_run(pool, trees[0], "run", extra=["--max-bytes", "1"])
    check(row["exit"] == 0 and row["role"] == "writer" and row["stdout"].strip() == "43"
          and row["pool"] == plain and "pools/" + other.name in row["evicted"],
          "an evicted pool is rebuilt on demand", row)

    def artifacts(row):
        return [p for p in (pool / "pools" / row["pool"]).rglob("*")
                if p.suffix in (".rlib", ".rmeta", ".o")]

    def mentions(paths, *needles):
        return [str(p) for p in paths if any(n in p.read_bytes() for n in needles)]

    private = [p for p in (pool / "private").glob("*/views/**/*.rlib")
               if "fixture_private" in p.name]
    check(artifacts(row) and private
          and not mentions(artifacts(row) + private, os.fsencode(root)),
          "no pooled or local library embeds a worktree or build directory path", row)
    # ELF names the section .debug_info and Mach-O __debug_info.
    check(not mentions(artifacts(row), b"debug_info") and mentions(private, b"debug_info"),
          "external packages carry no debug info, local packages keep theirs", row)
    plain = row["pool"]
    row = pool_run(pool, trees[0], "test", extra=["--debug-deps", "fixture-dev"])
    check(row["exit"] == 0 and row["role"] == "writer" and row["pool"] != plain
          and "test dev ... ok" in row["stdout"] and mentions(artifacts(row), b"debug_info"),
          "debug info for a named external package is built in its own pool", row)
    check(row.get("seeded_from") == plain and 0 < row["fresh"] < row["external"],
          "which reuses the unaffected units of the pool without it", row)
    row = pool_run(pool, trees[0], "run")
    check(row["role"] == "reader" and row["pool"] == plain and row["local"] == row["local_fresh"],
          "going back reads the pool without debug info and rebuilds nothing", row)
    program = Path(row["target"]) / "debug" / "fixture-app"
    seen = inspect(trees[0], program, "fixture_private::shift", "amount")
    if seen is None:
        print("skip no gdb or lldb here: values in the debugger are not checked")
    else:
        check("= 3" in seen, "a debugger reads a value in local code", seen)
        check("= 40" not in inspect(trees[0], program, "fixture_ext::ext_echo", "value"),
              "and none in an external package by default")
        row = pool_run(pool, trees[0], "build", extra=["--debug-deps", "fixture-ext"])
        seen = inspect(trees[0], program, "fixture_ext::ext_echo", "value")
        check(row["exit"] == 0 and "= 40" in seen,
              "and one in an external package built with --debug-deps", seen)
    row = pool_run(pool, trees[0], "run", extra=["--debug-deps", "nonsense"])
    check(row["exit"] != 0 and "not an external package" in row["stderr"],
          "an unknown package name is refused", row)
    row = pool_run(pool, trees[3], "run")
    gone = Path(row["private"])
    git(root / "source", "worktree", "remove", "--force", str(trees[3]))
    row = pool_run(pool, trees[0], "run")
    check(row["exit"] == 0 and row["evicted"] == [] and (gone / "project").exists(),
          "a worktree that cannot be found keeps its private directory for a day: "
          "a container sees only its own worktree", row)
    row = pool_run(pool, trees[0], "run", extra=["--missing-days", "0"])
    kept = [p for p in gone.rglob("*") if p.is_symlink()]
    check(row["exit"] == 0 and row["evicted"] == ["private/" + gone.name]
          and not (gone / "debugger").exists() and kept and all(p.exists() for p in kept)
          and not [p for p in gone.rglob("*") if p.is_file() and p.name != "build.lock"
                   and not p.is_symlink() and gone / "views" not in p.parents],
          "past that age its private directory is emptied without a quota, "
          "keeping only the links into the pool", row)
    row = pool_run(pool, trees[0], "run")
    check(row["evicted"] == [], "and it is not reported again", row)

    def caches(row):
        return list(Path(row["private"]).glob("views/*/*/incremental"))

    offset(trees[1], 1)
    idle = pool_run(pool, trees[1], "run")
    entry = "private/%s/incremental" % Path(idle["private"]).name
    row = pool_run(pool, trees[0], "run")
    check(caches(idle) and caches(row) and row["evicted"] == [],
          "incremental caches are left alone without a quota or an age limit", row)
    quota = skiff_pool.managed_bytes(pool) - 1
    row = pool_run(pool, trees[0], "run", extra=["--max-bytes", str(quota)])
    check(row["evicted"] == [entry] and not caches(idle) and caches(row)
          and (Path(idle["target"]) / "debug" / "fixture-app").exists(),
          "a quota first takes the incremental cache of an idle worktree, nothing else", row)
    idle = pool_run(pool, trees[1], "run")
    check(idle["stdout"].strip() == "41" and idle["role"] == "reader"
          and idle["local"] == idle["local_fresh"],
          "that worktree then rebuilds nothing while its source is unchanged", idle)
    offset(trees[1], 5)
    idle = pool_run(pool, trees[1], "run")
    check(idle["stdout"].strip() == "45" and caches(idle),
          "and its next edit builds correctly and brings the cache back", idle)
    row = pool_run(pool, trees[0], "run", extra=["--incremental-idle-days", "0.0000001"])
    check(row["evicted"] == [entry] and not caches(idle) and caches(row),
          "an age limit takes the incremental cache of an idle worktree too", row)

    # Worktrees with different lockfiles in one pool.
    git(trees[2], "checkout", "-q", "src/main.rs")
    offset(trees[2], 2)
    offset(trees[0], 3)
    write(root / "fixture-dev", "src/extra.rs", "// a later commit\n")
    write(root / "fixture-dev", "Cargo.toml",
          (PACKAGE % "fixture-dev").replace("0.1.0", "0.2.0"))  # so Cargo's unit hash differs
    commit(root / "fixture-dev")
    subprocess.run([CARGO, "update", "-p", "fixture-dev"], cwd=trees[2], check=True,
                   capture_output=True)
    check((trees[0] / "Cargo.lock").read_text() != (trees[2] / "Cargo.lock").read_text(),
          "two worktrees now have different lockfiles")
    first = pool_run(pool, trees[0], "test")
    second = pool_run(pool, trees[2], "test")
    check(first["exit"] == second["exit"] == 0 and first.get("pool") == second.get("pool") == plain
          and "test dev ... ok" in second["stdout"],
          "they use one pool and both pass their tests", [first, second])
    check(second["role"] == "writer" and 0 < second["fresh"] < second["external"],
          "the second reuses the units it has in common with the first and adds the rest", second)
    # The second tree goes first: the units it shares were compiled through
    # the first tree's build directory, whose links are stale by now.
    rows = [pool_run(pool, tree, "run") for tree in (trees[2], trees[0])]
    check([r["stdout"].strip() for r in rows] == ["42", "43"]
          and all(r["role"] == "reader" and r["pool"] == first["pool"] for r in rows),
          "afterwards both read the same generation and print their own value", rows)
    # The tree that compiled the units of the new lockfile leaves it, and
    # another tree arrives there.
    newer = (trees[2] / "Cargo.lock").read_text()
    git(trees[2], "checkout", "-q", "Cargo.lock")
    back = pool_run(pool, trees[2], "test")
    (trees[0] / "Cargo.lock").write_text(newer)
    row = pool_run(pool, trees[0], "test")
    check(back["exit"] == row["exit"] == 0 and back["role"] == row["role"] == "reader"
          and row["fresh"] == row["external"] and "test dev ... ok" in row["stdout"],
          "units stay usable by others after the worktree that compiled them "
          "changes its lockfile", [back, row])

    # Another profile and another target use the same pool.
    for tree in (trees[2], trees[0]):
        pool_run(pool, tree, "run")
    rows = [pool_run(pool, tree, "run", "--release") for tree in (trees[2], trees[0])]
    check([r["stdout"].strip() for r in rows] == ["42", "43"] and rows[0]["role"] == "writer"
          and rows[1]["role"] == "reader" and rows[1]["fresh"] == rows[1]["external"] > 0
          and rows[0]["pool"] == rows[1]["pool"] == plain
          and (trees[0] / "target" / "release" / "fixture-app").exists(),
          "the release profile is pooled: one tree builds its units, the other reads them", rows)
    wasm = "wasm32-unknown-unknown"
    libdir = subprocess.run(["rustc", "--print", "target-libdir", "--target", wasm],
                            capture_output=True, text=True).stdout.strip()
    if not (libdir and Path(libdir).is_dir()):
        print("skip target %s is not installed: building for another target is not checked" % wasm)
    else:
        rows = [pool_run(pool, tree, "build", "--target", wasm) for tree in (trees[2], trees[0])]
        check(all(r["exit"] == 0 for r in rows) and rows[0]["role"] == "writer"
              and rows[1]["role"] == "reader" and rows[1]["fresh"] == rows[1]["external"] > 0
              and rows[1]["pool"] == plain
              and (trees[0] / "target" / wasm / "debug" / "fixture-app.wasm").exists(),
              "another target is pooled the same way", rows)
        write(trees[2], ".cargo/config.toml", '[build]\ntarget = "%s"\n' % wasm)
        row = pool_run(pool, trees[2], "build")
        check(row["exit"] == 0 and row["role"] == "reader" and row["fresh"] == row["external"] > 0
              and row["local"] == row["local_fresh"],
              "and a target set in Cargo's configuration is the same build", row)
        (trees[2] / ".cargo" / "config.toml").unlink()
    rows = [pool_run(pool, tree, "run") for tree in (trees[2], trees[0])]
    check([r["stdout"].strip() for r in rows] == ["42", "43"]
          and all(r["role"] == "reader" and r["local"] == r["local_fresh"] for r in rows),
          "and the dev build for the host is untouched by both", rows)
    git(root / "source", "worktree", "remove", "--force", str(trees[2]))
    row = pool_run(pool, trees[0], "run", "--release", extra=["--missing-days", "0"])
    check(row["exit"] == 0 and row["role"] == "reader" and row["fresh"] == row["external"]
          and row["local"] == row["local_fresh"] and len(row["evicted"]) == 1,
          "release units stay usable after the worktree that compiled them is deleted", row)

    # A debugger started somewhere else, with and without the generated file.
    offset(trees[0], 3)
    row = pool_run(pool, trees[0], "build", extra=["--debug-deps", "fixture-ext"])
    program = Path(row["target"]) / "debug" / "fixture-app"
    for debugger, option, name in (("gdb", "-x", "gdbinit"), ("lldb", "-s", "lldbinit")):
        if not shutil.which(debugger):
            print("skip no %s here: its generated configuration is not checked" % debugger)
            continue
        for function, line in (("fixture_private::shift", "pub fn shift(amount"),
                               ("fixture_ext::ext_echo", "pub fn ext_echo(value")):
            show = [debugger, "-q", "-batch", "-ex", "break " + function, "-ex", "run",
                    "-ex", "list"] if debugger == "gdb" else [
                    debugger, "-b", "-o", "breakpoint set -n " + function.split("::")[-1],
                    "-o", "run", "-o", "source list"]

            def listing(*init):
                proc = subprocess.run([*show[:1], *init, *show[1:], str(program)], cwd="/",
                                      capture_output=True, text=True, timeout=120)
                return proc.stdout + proc.stderr
            with_file = listing(option, str(Path(row["debugger"]) / name))
            check(line in with_file and line not in listing(),
                  "%s started elsewhere lists %s only with the generated file"
                  % (debugger, function), with_file)

    # The forwarder: `cargo` on PATH.
    shim = dict(os.environ, SKIFF_POOL_ROOT=str(pool),
                PATH=str(TOOL.parent / "shim") + os.pathsep + os.environ["PATH"])

    def cargo(cwd, *args):
        return subprocess.run(["cargo", *args], cwd=cwd, env=shim, capture_output=True, text=True)
    lines = (pool / "log.jsonl").read_text().splitlines()
    proc = cargo(trees[0] / "src", "run")
    last = json.loads((pool / "log.jsonl").read_text().splitlines()[-1])
    check(proc.returncode == 0 and proc.stdout.strip() == "43" and last["role"] == "reader"
          and last["tree"] == Path(row["private"]).name
          and len((pool / "log.jsonl").read_text().splitlines()) == len(lines) + 1,
          "through the forwarder, from a subdirectory, `cargo run` reads the pool "
          "and uses the worktree's one private directory", [proc.stdout, proc.stderr, last])
    proc = cargo(trees[0], "metadata", "--format-version=1", "--no-deps")
    check(proc.returncode == 0 and '"packages"' in proc.stdout
          and len((pool / "log.jsonl").read_text().splitlines()) == len(lines) + 1,
          "and other subcommands go to the real Cargo untouched", proc.stderr)
    proc = cargo(trees[0], "build", "--config=build.jobs=1")
    last = json.loads((pool / "log.jsonl").read_text().splitlines()[-1])
    check(proc.returncode == 0 and last["role"] == "private" and "reason" in last,
          "and a fallback is logged with its reason", [proc.stderr, last])

    manifest = trees[1] / "Cargo.toml"
    manifest.write_text(manifest.read_text().replace('version="0.1.0"', 'version="0.2.0"', 1))
    stale = (trees[1] / "Cargo.lock").read_text()
    row = pool_run(pool, trees[1], "run", "--locked")
    check(row["exit"] != 0 and row.get("role") == "private"
          and "error" in row.get("reason", "")
          and (trees[1] / "Cargo.lock").read_text() == stale,
          "with --locked, a lockfile that Cargo would have to update is left to "
          "plain Cargo, which refuses", row)
    row = pool_run(pool, trees[1], "run")
    check(row["exit"] == 0 and row.get("role") in ("reader", "writer")
          and row["stdout"].strip() == "45"
          and (trees[1] / "Cargo.lock").read_text() != stale,
          "without it, Cargo updates the lockfile as the plain command would and "
          "the build is pooled", row)

    # A build script of the pool that reads the environment: Cargo rebuilds
    # the unit when the variable changes, which it cannot do over sealed files.
    if shutil.which("cargo-clippy"):
        row = pool_run(pool, trees[0], "clippy")
        check(row["exit"] == 0 and row.get("role") in ("reader", "writer"),
              "`cargo clippy` goes through the pool", row)
    else:
        print("skip cargo-clippy is not installed: clippy is not checked")
    os.environ["FIXTURE_FAIL"] = "0"
    row = pool_run(pool, trees[0], "run")
    check(row["exit"] == 0 and row.get("role") == "writer" and row["stdout"].strip() == "43",
          "a unit of the pool that Cargo finds out of date is rebuilt in the pool", row)
    row = pool_run(pool, trees[0], "run")
    check(row["exit"] == 0 and row.get("role") == "reader",
          "and is read from there afterwards", row)
    row = pool_run(pool, trees[1], "run")
    check(row["exit"] == 0 and row.get("role") in ("reader", "writer"),
          "also by another worktree", row)
    os.environ["FIXTURE_FAIL"] = "1"
    row = pool_run(pool, trees[0], "build")
    del os.environ["FIXTURE_FAIL"]
    last = json.loads((pool / "log.jsonl").read_text().splitlines()[-1])
    check(row["exit"] != 0 and row.get("role") == "private"
          and row.get("reason") == "the build failed outside local code"
          and any("error" in line for line in last.get("detail", []))
          and any("asked to fail" in line for line in last.get("detail", [])),
          "a build that fails in a package of the pool is logged with what Cargo said", last)
    row = pool_run(pool, trees[0], "run")
    check(row["exit"] == 0 and row.get("role") in ("reader", "writer")
          and row["stdout"].strip() == "43",
          "and the pool serves the worktree again afterwards", row)

    # Tests that run for long must not keep other worktrees from adding to
    # the pool: the writer only builds, the tests run afterwards as a reader.
    go = root / "go"
    write(trees[0], "tests/wait.rs", '#[test] fn waits() { for _ in 0..600 {\n'
          ' if std::path::Path::new(%s).exists() { return; }\n'
          ' std::thread::sleep(std::time::Duration::from_millis(100)); }\n'
          ' panic!("nobody else got to build"); }\n' % json.dumps(str(go)))
    pool2, rows = root / "pool2", {}
    tester = threading.Thread(
        target=lambda: rows.update(test=pool_run(pool2, trees[0], "test")))
    tester.start()
    while tester.is_alive() and not list(pool2.glob("pools/*/current")):
        time.sleep(0.1)
    row = pool_run(pool2, trees[1], "build", extra=["--refresh"])
    done = tester.is_alive()
    go.write_text("")
    tester.join()
    check(row["exit"] == 0 and row.get("role") == "writer" and done
          and rows["test"]["exit"] == 0 and rows["test"].get("role") == "writer"
          and "test waits ... ok" in rows["test"]["stdout"],
          "while one worktree's tests run, another worktree adds to the pool",
          [row, rows])
    print("all checks passed in " + str(root))


if __name__ == "__main__":
    main()
