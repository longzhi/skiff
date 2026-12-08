#!/usr/bin/env python3
"""Cargo RUSTC_WRAPPER: append one byte per compilation, then exec rustc."""
import os
from pathlib import Path
import re
import sys


def option(args, name):
    for index, arg in enumerate(args):
        if arg == name:
            return args[index + 1]
        if arg.startswith(name + "="):
            return arg[len(name) + 1:]
    return ""


compiler, *args = sys.argv[1:]
out = option(args, "--out-dir")
emit = set(option(args, "--emit").split(","))
if out and option(args, "--crate-name") and emit.intersection({"link", "metadata"}):
    pool = Path(os.environ["POOL_COUNT_ROOT"])
    parts = Path(out).resolve().relative_to(pool).parts
    external = (len(parts) >= 3 and re.fullmatch(r"generation-[0-9a-f]{32}", parts[0])
                and parts[1] == "units")
    fd = os.open(os.environ["POOL_COUNT_LOG"], os.O_WRONLY | os.O_APPEND)
    try:
        os.write(fd, b"E" if external else b"L")
    finally:
        os.close(fd)
os.execvp(compiler, [compiler, *args])
