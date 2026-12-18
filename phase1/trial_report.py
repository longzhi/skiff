#!/usr/bin/env python3
"""Summarise POOL/log.jsonl: how many invocations, how many fell back and why.

    trial_report.py POOL [SINCE_DAYS]
"""
from collections import Counter
import json
from pathlib import Path
import statistics
import sys
import time


def main():
    root = Path(sys.argv[1])
    since = time.time() - float(sys.argv[2]) * 86400 if len(sys.argv) > 2 else 0
    log = root / "log.jsonl"
    if not log.is_file():
        sys.exit("no %s: no build has gone through the tool with this pool root yet.\n"
                 "Check `which cargo`, and SKIFF_POOL_ROOT if you set it." % log)
    rows = [json.loads(line) for line in log.read_text().splitlines()]
    rows = [row for row in rows if row["time"] >= since]
    if not rows:
        sys.exit("no invocations")
    roles = Counter(row["role"] for row in rows)
    print("invocations: %d in %d worktrees" % (len(rows), len({row["tree"] for row in rows})))
    for role, count in roles.most_common():
        seconds = statistics.median(row["seconds"] for row in rows if row["role"] == role)
        print("  %-8s %5d  %5.1f%%  median %.1f s" % (role, count, 100 * count / len(rows), seconds))
    reasons = Counter(row["reason"] for row in rows if "reason" in row)
    if reasons:
        print("fallback reasons:")
        for reason, count in reasons.most_common():
            print("  %5d  %s" % (count, reason))
    for what in ("pool", "worktree"):
        waits = sorted(row["waited"][what] for row in rows if what in row.get("waited", {}))
        if waits:
            print("waited for the %s: %d invocations, median %.1f s, longest %.1f s, %.1f s in all"
                  % (what, len(waits), statistics.median(waits), waits[-1], sum(waits)))
    said = Counter(row["detail"][0] for row in rows if row.get("detail"))
    if said:
        print("what Cargo said first when a pooled build failed:")
        for line, count in said.most_common():
            print("  %5d  %s" % (count, line))
    failed = sum(1 for row in rows if row.get("code"))
    print("exit code not 0: %d (includes ordinary compile and test failures)" % failed)
    pooled = [row for row in rows if "external" in row]
    if pooled:
        external = sum(row["external"] for row in pooled)
        print("external units: %d used, %d compiled" % (
            external, external - sum(row["fresh"] for row in pooled)))


if __name__ == "__main__":
    main()
