"""Single-user prototype for the Cargo 1.102 nightly debug build layout."""

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid


@contextmanager
def lock(path):
    with path.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def checkpoint(name):
    """The acceptance harness replaces this function in the writer process."""


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def inventory(directory):
    result = {}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            raise ValueError("links inside external artifacts are unsupported")
        if path.is_file():
            result[str(path.relative_to(directory))] = digest(path)
    return result


def version(tool, *args):
    return subprocess.check_output([tool, *args], text=True).strip()


def build(cargo, project, view, target, names, units, packages, writer):
    layout = view / "debug" / "build"
    layout.mkdir(parents=True, exist_ok=True)
    for name in names:
        dest = units / name
        if writer:
            dest.mkdir(exist_ok=True)
        link = layout / name
        if not link.is_symlink():
            link.symlink_to(dest, target_is_directory=True)
        if link.resolve(strict=True) != dest:
            raise ValueError("unexpected directory in private build view")
    env = dict(
        os.environ, CARGO_BUILD_BUILD_DIR=str(view), CARGO_TARGET_DIR=str(target)
    )
    cmd = [cargo, "build", "--frozen", "--message-format=json"]
    # Cargo children can outlive a killed writer. Each writer owns a unique
    # generation, so an orphan can never write into its successor's generation.
    with subprocess.Popen(
        cmd, env=env, cwd=project, stdout=subprocess.PIPE, text=True
    ) as proc:
        seen = fresh = 0
        for line in proc.stdout:
            msg = json.loads(line)
            if msg["reason"] == "compiler-message":
                sys.stderr.write(msg["message"].get("rendered") or "")
            if msg["reason"] != "compiler-artifact":
                continue
            shared = msg["package_id"] in packages
            for filename in msg["filenames"]:
                in_pool = units in Path(filename).resolve(strict=True).parents
                if shared != in_pool:
                    raise ValueError("unsupported Cargo output layout")
            if shared:
                seen += 1
                fresh += int(msg["fresh"])
                if writer:
                    checkpoint("writing")
        if proc.wait():
            raise RuntimeError("cargo build failed")
    if not writer and fresh != seen:
        raise ValueError("reader encountered a cold unit")
    return {"external": seen, "fresh": fresh, "target": str(target)}


def run(root, project, refresh=False):
    root = root.resolve()
    project = project.resolve()
    if os.geteuid() == 0:
        raise ValueError("run as an ordinary user for read-only permissions")
    cargo = os.environ.get("CARGO", "cargo")
    cargo_version = version(cargo, "-V")
    if not cargo_version.startswith("cargo 1.102.0-nightly "):
        raise ValueError("unsupported Cargo layout: " + cargo_version)
    compiler = version(os.environ.get("RUSTC", "rustc"), "-vV")
    host = next(
        line.split(": ", 1)[1]
        for line in compiler.splitlines()
        if line.startswith("host: ")
    )
    meta = json.loads(
        subprocess.check_output(
            [
                cargo,
                "metadata",
                "--frozen",
                "--format-version=1",
                "--filter-platform",
                host,
            ],
            cwd=project,
            text=True,
        )
    )
    local = {p["name"] for p in meta["packages"] if p["source"] is None}
    packages = {
        p["id"]: p["name"]
        for p in meta["packages"]
        if p["source"] is not None and p["name"] not in local
    }
    key = {
        "cargo": cargo_version,
        "rustc": compiler,
        "lock": digest(Path(meta["workspace_root"]) / "Cargo.lock"),
        "packages": sorted(packages),
        "rustflags": os.environ.get("RUSTFLAGS"),
        "encoded_flags": os.environ.get("CARGO_ENCODED_RUSTFLAGS"),
    }
    root.mkdir(parents=True, exist_ok=True)
    current = root / "current"
    tree = root / "private" / hashlib.sha256(os.fsencode(project)).hexdigest()
    tree.mkdir(parents=True, exist_ok=True)
    with lock(tree / "build.lock"):
        pending = root / "pending"

        def pin_current():
            if not current.is_symlink():
                return None
            pin = current.resolve(strict=True)
            if json.loads((pin / "manifest.json").read_text())["key"] != key:
                raise ValueError("incompatible inputs: use a separate pool")
            return pin

        pin = pin_current()
        with (root / "writer.lock").open("a") as writer_lock:
            exclusive = True
            if pin is not None and not refresh:
                try:
                    fcntl.flock(writer_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    exclusive = False
            else:
                fcntl.flock(writer_lock, fcntl.LOCK_EX)
            if exclusive:
                pin = pin_current()
                if pin and pending.exists() and pending.read_text() == pin.name:
                    pending.unlink()
            if exclusive and (pin is None or refresh or pending.exists()):
                gen = root / ("generation-" + uuid.uuid4().hex)
                intent = root / ".intent"
                intent.write_text(gen.name)
                intent.replace(pending)
                units = gen / "units"
                units.mkdir(parents=True)
                private = tree / gen.name
                result = build(
                    cargo,
                    project,
                    private / "view",
                    private / "target",
                    set(packages.values()),
                    units,
                    packages,
                    True,
                )
                checkpoint("before-seal")
                manifest = {"key": key, "files": inventory(units)}
                (gen / "manifest.json").write_text(json.dumps(manifest, sort_keys=True))
                for path in list(gen.rglob("*")) + [gen]:
                    path.chmod(path.stat().st_mode & ~0o222)
                tmp = root / (".next-" + gen.name)
                tmp.symlink_to(gen.name, target_is_directory=True)
                checkpoint("before-switch")
                os.replace(tmp, current)
                checkpoint("after-switch")
                pending.unlink()
                return dict(result, role="writer", generation=gen.name)
        private = tree / pin.name
        result = build(
            cargo,
            project,
            private / "view",
            private / "target",
            set(packages.values()),
            pin / "units",
            packages,
            False,
        )
        return dict(result, role="reader", generation=pin.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pool", type=Path)
    parser.add_argument("project", type=Path)
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.pool, args.project, args.refresh)))
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as err:
        sys.exit(str(err))
