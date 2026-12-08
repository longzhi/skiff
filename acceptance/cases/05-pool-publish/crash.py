"""Exercise the external pool with real Cargo builds and SIGKILL on POSIX."""

import concurrent.futures
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
import external_pool as pool


def wait_file(path, child):
    deadline = time.monotonic() + 60
    while not path.exists():
        if child.poll() is not None or time.monotonic() > deadline:
            raise RuntimeError("writer did not reach the injection point")
        time.sleep(0.002)


def writer():
    root, tree, gate, phase = sys.argv[2:]
    gate = Path(gate)

    def pause(name):
        if phase == "race" and name == "after-switch":
            while True:
                time.sleep(0.01)
        if name == phase or (phase == "race" and name == "before-switch"):
            (gate / "ready").touch()
            while not (gate / "go").exists():
                time.sleep(0.001)

    pool.checkpoint = pause
    if phase == "writing":
        # The dependency's real build script signals in the middle of a write.
        os.environ["POOL_CASE_GATE"] = str(gate)
        pool.checkpoint = lambda name: None
    pool.run(Path(root), Path(tree), refresh=True)


def fixture(base):
    dep = base / "dep"
    (dep / "src").mkdir(parents=True)
    (dep / "Cargo.toml").write_text(
        '[package]\nname="external-probe"\nversion="0.1.0"\nedition="2021"\n'
    )
    (dep / "src/lib.rs").write_text("pub fn value() -> u32 { 40 }\n")
    (dep / "build.rs").write_text("""
use std::{env,fs,path::PathBuf,thread,time::Duration,io::Write};
fn main() {
    let mut f = fs::File::create(PathBuf::from(env::var_os("OUT_DIR").unwrap()).join("probe")).unwrap();
    f.write_all(b"left").unwrap();
    if let Some(dir) = env::var_os("POOL_CASE_GATE") {
        let d = PathBuf::from(dir);
        fs::write(d.join("ready"), b"").unwrap();
        while !d.join("go").exists() { thread::sleep(Duration::from_millis(2)); }
    }
    f.write_all(b"right").unwrap();
    println!("cargo:rerun-if-changed=build.rs");
}
""")
    for args in (
        ["init", "-q"],
        ["add", "."],
        [
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "fixture",
        ],
    ):
        subprocess.run(["git", *args], cwd=dep, check=True)
    trees = []
    for i in range(4):
        tree = base / ("tree" + str(i))
        (tree / "src").mkdir(parents=True)
        (tree / "Cargo.toml").write_text(
            '[package]\nname="reader"\nversion="0.1.0"\nedition="2021"\n'
            + '[dependencies]\nexternal-probe={git="'
            + dep.as_uri()
            + '"}\n'
        )
        (tree / "src/main.rs").write_text(
            'fn main(){println!("{}",external_probe::value()+' + str(i) + ");}\n"
        )
        if i == 0:
            subprocess.run(
                [os.environ.get("CARGO", "cargo"), "generate-lockfile"],
                cwd=tree,
                check=True,
            )
        else:
            (tree / "Cargo.lock").write_bytes((trees[0] / "Cargo.lock").read_bytes())
        trees.append(tree)
    return trees


def inspect(root):
    try:
        pin = (
            (root / "current").readlink()
            if hasattr(Path, "readlink")
            else Path(os.readlink(root / "current"))
        )
    except FileNotFoundError:
        return None
    gen = root / pin
    expected = json.loads((gen / "manifest.json").read_text())["files"]
    assert expected == pool.inventory(gen / "units")
    probes = list((gen / "units").rglob("probe"))
    assert probes and all(f.read_bytes() == b"leftright" for f in probes)
    return str(pin)


def main(base):
    trees = fixture(base)
    root = base / "pool"
    rows = []
    for i, phase in enumerate(
        [
            "writing",
            "writing",
            "before-seal",
            "before-switch",
            "after-switch",
            "race",
            "race",
            "race",
        ]
    ):
        gate = base / ("gate" + str(i))
        gate.mkdir()
        old = inspect(root)
        proc = subprocess.Popen(
            [
                sys.executable,
                __file__,
                "writer",
                str(root),
                str(trees[0]),
                str(gate),
                phase,
            ]
        )
        end = threading.Event()
        observed = []

        def observe():
            while not end.is_set():
                observed.append(inspect(root))
                time.sleep(0.002)

        with concurrent.futures.ThreadPoolExecutor(1) as executor:
            monitor = executor.submit(observe)
            try:
                wait_file(gate / "ready", proc)
                if old:
                    live = pool.run(root, trees[1])
                    assert live["role"] == "reader"
                    assert (live["generation"] == old) == (phase != "after-switch")
                    assert (
                        subprocess.check_output(
                            [Path(live["target"]) / "debug/reader"], text=True
                        ).strip()
                        == "41"
                    )
                if phase == "race":
                    (gate / "go").touch()
                    time.sleep((i - 5) * 0.0015)
                os.kill(proc.pid, signal.SIGKILL)
                assert proc.wait() == -signal.SIGKILL
                at_kill = inspect(root)
                if phase in ("writing", "before-seal", "before-switch"):
                    assert at_kill == old
                if phase == "after-switch":
                    assert at_kill != old
            finally:
                (gate / "go").touch()
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                end.set()
                monitor.result()
        assert set(observed) <= {old, at_kill}
        with concurrent.futures.ThreadPoolExecutor(4) as executor:
            results = list(executor.map(lambda tree: pool.run(root, tree), trees))
        values = [
            int(
                subprocess.check_output([Path(r["target"]) / "debug/reader"], text=True)
            )
            for r in results
        ]
        assert (
            values == [40, 41, 42, 43]
            and inspect(root) is not None
            and not (root / "pending").exists()
        )
        rows.append(
            dict(
                phase=phase,
                previous=old is not None,
                at_kill="old"
                if at_kill == old and old
                else "new"
                if at_kill
                else "absent",
                observations=len(observed),
                outputs=values,
                recovery_writers=sum(r["role"] == "writer" for r in results),
            )
        )
    print(json.dumps(rows))


if __name__ == "__main__":
    if sys.argv[1:2] == ["writer"]:
        writer()
    else:
        # Retain the isolated root for inspection, including unpublished generations.
        directory = Path(
            tempfile.mkdtemp(
                prefix="pool-crash-", dir=os.environ.get("TMPDIR") or "/tmp"
            )
        )
        os.environ["CARGO_HOME"] = str(directory / "cargo-home")
        print("scratch:", directory, file=sys.stderr)
        main(directory)
