"""Build four same-commit worktrees concurrently; execute all four after each barrier."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import tempfile

from measure import measure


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


def fixture(root):
    dep = root / "dep"
    write(dep, "Cargo.toml", '[package]\nname="fixture-ext"\nversion="0.1.0"\nedition="2021"\n')
    write(dep, "src/lib.rs", "pub fn base() -> u32 { 40 }\n")
    write(dep, "build.rs", 'fn main() { println!("cargo:rerun-if-changed=build.rs"); }\n')
    git(dep, "init", "-q")
    commit(dep)

    src = root / "source"
    write(src, "Cargo.toml", '[package]\nname="fixture-app"\nversion="0.1.0"\nedition="2021"\n'
          + '[dependencies]\nfixture-private={path="private"}\nfixture-ext={git="'
          + dep.as_uri() + '"}\n')
    write(src, "private/Cargo.toml", '[package]\nname="fixture-private"\nversion="0.1.0"\nedition="2021"\n')
    write(src, "private/src/lib.rs", "pub fn offset() -> u32 { 0 }\n")
    write(src, "src/main.rs", 'fn main() { println!("{}", fixture_ext::base() + fixture_private::offset()); }\n')
    subprocess.run([os.environ.get("CARGO", "cargo"), "generate-lockfile"], cwd=src, check=True)
    git(src, "init", "-q")
    commit(src)
    trees = [root / ("tree-" + str(i)) for i in range(4)]
    for tree in trees:
        git(src, "worktree", "add", "-q", "--detach", str(tree), "HEAD")
    return trees


def trial(pool, trees, offsets, name):
    for tree, offset in zip(trees, offsets):
        write(tree, "private/src/lib.rs", "pub fn offset() -> u32 { " + str(offset) + " }\n")
    with ThreadPoolExecutor(4) as executor:
        rows = list(executor.map(lambda tree: measure(pool, tree), trees))
    if len({r["generation"] for r in rows}) != 1:
        raise RuntimeError("worktrees used different generations")
    for row, offset in zip(rows, offsets):
        exe = Path(row.pop("target")) / "debug" / "fixture-app"
        result = subprocess.check_output([str(exe)], text=True).strip()
        if result != str(40 + offset):
            raise RuntimeError("wrong tree output: " + result)
        row.update(expected=40 + offset, actual=int(result))
        del row["generation"]
    writers = [r for r in rows if r["role"] == "writer"]
    if len(writers) != int(name == "cold"):
        raise RuntimeError("unexpected publisher count")
    for row in rows:
        if row["external"] != 2 or row["fresh"] != (0 if row["role"] == "writer" else 2):
            raise RuntimeError("unexpected reuse of the library or its build script")
    return rows


if __name__ == "__main__":
    root = Path(tempfile.mkdtemp(prefix="pool-four-", dir=os.environ.get("TMPDIR") or "/tmp")).resolve()
    os.environ["CARGO_HOME"] = str(root / "cargo-home")
    trees = fixture(root)
    pool = root / "pool"
    results = {}
    for name, offsets in [("cold", [0,1,2,3]), ("hot", [0,1,2,3]), ("reverse", [3,2,1,0])]:
        results[name] = trial(pool, trees, offsets, name)
    print(json.dumps(results, indent=2))
