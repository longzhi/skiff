"""Measure one successful invocation of the private-view prototype."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def measure(pool, tree, refresh=False):
    if os.environ.get("RUSTC_WRAPPER") or os.environ.get("RUSTC_WORKSPACE_WRAPPER"):
        raise ValueError("use a toolchain without an existing compiler wrapper")
    pool = Path(pool).resolve()
    with tempfile.TemporaryDirectory() as scratch:
        log = Path(scratch) / "calls"
        log.touch()
        env = dict(os.environ, RUSTC_WRAPPER=str(HERE / "rustc_count.py"),
                   POOL_COUNT_ROOT=str(pool), POOL_COUNT_LOG=str(log))
        cmd = [sys.executable, str(HERE / "external_pool.py"), str(pool), str(tree)]
        if refresh:
            cmd.append("--refresh")
        row = json.loads(subprocess.check_output(cmd, env=env, text=True))
        counts = log.read_bytes()
    seen, fresh = row["external"], row["fresh"]
    actual = counts.count(b"E")
    if actual != seen - fresh:
        raise RuntimeError("Cargo misses and external compiler invocation count differ")
    return dict(row, external_rustc=actual, private_rustc=counts.count(b"L"),
                fresh_fraction=(fresh / seen if seen else None))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pool", type=Path)
    parser.add_argument("tree", type=Path)
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    result = measure(args.pool, args.tree, args.refresh)
    del result["target"]
    print(json.dumps(result))
