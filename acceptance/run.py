#!/usr/bin/env python3
"""Acceptance runner for Skiff.

Each case under acceptance/cases/ is a tiny Cargo project (base/) plus variants
of some of its files (variants/a, variants/b, ...). The runner copies a case to a
scratch directory, applies the variants in the order the case lists (normally
A, then B, then A again) and runs `<cmd> run --quiet` after each one. It records
the exit code, whether the program started, what it printed and which compiler
error codes appeared, and compares that with the case's expected.json.

    python3 acceptance/run.py                  reference run with cargo, fresh build each step
    python3 acceptance/run.py --mode cached    keep the build cache between steps
    python3 acceptance/run.py --cmd skiff      run a candidate tool instead of cargo
    python3 acceptance/run.py --record         rewrite expected.json from this run

The three-way comparison described in docs/design.md is three invocations:
clean cargo (the reference), clean candidate, cached candidate. A candidate that
fails when clean has a front-end defect. A candidate that fails only when cached
reused a stale result.

Standard library only. Python 3.8 or later.
"""
import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CASES_DIR = os.path.join(HERE, "cases")
SENTINEL = "skiff-acceptance: started"
ERROR_RE = re.compile(r"error\[(E\d{4})\]")
COMPARED = ("exit_code", "started", "stdout", "error_codes")


def overlay(src, dst):
    """Copy every file under src onto dst and give it a fresh modification time."""
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        out = dst if rel == "." else os.path.join(dst, rel)
        os.makedirs(out, exist_ok=True)
        for name in files:
            target = os.path.join(out, name)
            shutil.copyfile(os.path.join(root, name), target)
            now = time.time()
            os.utime(target, (now, now))


def remove_build_dirs(work):
    for root, dirs, _files in os.walk(work):
        if "target" in dirs:
            shutil.rmtree(os.path.join(root, "target"), ignore_errors=True)
            dirs.remove("target")


def run_step(cmd, cwd, timeout):
    env = dict(os.environ, CARGO_TERM_COLOR="never")
    try:
        proc = subprocess.run(
            cmd + ["run", "--quiet"], cwd=cwd, env=env,
            capture_output=True, text=True, timeout=timeout,
        )
        code, out, err = proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        code, out, err = -1, "", "timed out after %d seconds" % timeout
    except FileNotFoundError:
        sys.exit("error: command not found: %s" % cmd[0])
    lines = out.splitlines()
    observed = {
        "exit_code": code,
        "started": SENTINEL in lines,
        "stdout": [line for line in lines if line != SENTINEL],
        "error_codes": sorted(set(ERROR_RE.findall(err))),
    }
    return observed, err


def describe(step):
    parts = ["exit %d" % step["exit_code"], "started" if step["started"] else "not started"]
    if step["stdout"]:
        parts.append("printed %s" % " | ".join(step["stdout"]))
    if step["error_codes"]:
        parts.append("errors %s" % ", ".join(step["error_codes"]))
    return ", ".join(parts)


def toolchain_description(cmd):
    try:
        out = subprocess.run(cmd + ["--version"], capture_output=True, text=True, timeout=60).stdout.strip()
        return out or "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def run_case(name, args, cmd):
    case_dir = os.path.join(CASES_DIR, name)
    with open(os.path.join(case_dir, "case.json"), encoding="utf-8") as f:
        case = json.load(f)
    work = tempfile.mkdtemp(prefix="skiff-acceptance-")
    shutil.copytree(os.path.join(case_dir, "base"), work, dirs_exist_ok=True)
    run_dir = os.path.normpath(os.path.join(work, case.get("run_in", ".")))
    observed_steps = []
    last_build_end = 0.0
    try:
        for variant in case["steps"]:
            if args.mode == "cached":
                # Make sure the edit is visibly newer than the previous build,
                # even on file systems with one-second timestamps.
                wait = 1.1 - (time.time() - last_build_end)
                if wait > 0:
                    time.sleep(wait)
            overlay(os.path.join(case_dir, "variants", variant), work)
            if args.mode == "clean":
                remove_build_dirs(work)
                if args.clean_cmd:
                    subprocess.run(shlex.split(args.clean_cmd), cwd=run_dir, timeout=args.timeout)
            observed, stderr = run_step(cmd, run_dir, args.timeout)
            last_build_end = time.time()
            observed["variant"] = variant
            observed_steps.append(observed)
            if args.verbose and stderr.strip():
                sys.stderr.write(stderr)
    finally:
        if args.keep:
            print("  kept scratch directory: %s" % work)
        else:
            shutil.rmtree(work, ignore_errors=True)
    return case, observed_steps


def main():
    ap = argparse.ArgumentParser(description="Run the Skiff acceptance cases.")
    ap.add_argument("--cmd", default="cargo", help="tool to run as `<cmd> run --quiet` (default: cargo)")
    ap.add_argument("--mode", choices=("clean", "cached"), default="clean",
                    help="clean: remove build output before every step; cached: keep it between steps")
    ap.add_argument("--clean-cmd", help="extra command to run before each step in clean mode, "
                                        "for tools that keep a cache outside target/")
    ap.add_argument("--case", action="append", default=[], help="only run cases whose name contains this text")
    ap.add_argument("--record", action="store_true", help="write expected.json from this run instead of comparing")
    ap.add_argument("--keep", action="store_true", help="keep the scratch directories")
    ap.add_argument("--timeout", type=int, default=600, help="seconds allowed per step (default: 600)")
    ap.add_argument("--verbose", action="store_true", help="show the tool's stderr")
    args = ap.parse_args()

    cmd = shlex.split(args.cmd)
    names = sorted(
        n for n in os.listdir(CASES_DIR)
        if os.path.isfile(os.path.join(CASES_DIR, n, "case.json"))
        and (not args.case or any(text in n for text in args.case))
    )
    if not names:
        sys.exit("error: no matching cases")

    print("tool: %s (%s), mode: %s" % (args.cmd, toolchain_description(cmd), args.mode))
    failures = 0
    for name in names:
        case, observed_steps = run_case(name, args, cmd)
        expected_path = os.path.join(CASES_DIR, name, "expected.json")
        print("\n%s: %s" % (name, case["title"]))
        if args.record:
            with open(expected_path, "w", encoding="utf-8") as f:
                json.dump({"recorded_with": toolchain_description(cmd), "steps": observed_steps}, f, indent=2)
                f.write("\n")
            for i, step in enumerate(observed_steps, 1):
                print("  recorded step %d (%s): %s" % (i, step["variant"], describe(step)))
            continue
        with open(expected_path, encoding="utf-8") as f:
            expected_steps = json.load(f)["steps"]
        for i, (got, want) in enumerate(zip(observed_steps, expected_steps), 1):
            same = all(got[key] == want[key] for key in COMPARED)
            print("  %s step %d (%s): %s" % ("PASS" if same else "FAIL", i, got["variant"], describe(got)))
            if not same:
                failures += 1
                print("       expected: %s" % describe(want))
        if len(observed_steps) != len(expected_steps):
            failures += 1
            print("  FAIL: ran %d steps, expected.json has %d" % (len(observed_steps), len(expected_steps)))

    if args.record:
        print("\nexpected.json rewritten for %d case(s)." % len(names))
        return
    print("\n%s" % ("all cases match the reference." if not failures else "%d step(s) differ from the reference." % failures))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
