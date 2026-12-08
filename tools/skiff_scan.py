#!/usr/bin/env python3
"""skiff_scan.py: measure how much Rust build output is duplicated on this machine.

Read-only. It lists directories, reads file sizes, and reads Cargo.lock files and
the .d files inside target directories. It never modifies or deletes anything.
Standard library only. Python 3.8 or later.

    python3 tools/skiff_scan.py ~/code ~/work           scan one or more roots
    python3 tools/skiff_scan.py ~/code --hash           also compare file contents (reads files, slow)
    python3 tools/skiff_scan.py ~/code --json out.json  also save a machine-readable result

It answers four questions:
    1. Where does the space in target directories go?
    2. How many copies of each dependency are on disk, and how many of them are
       the very same build unit?
    3. Is the duplication between worktrees of one repository, or between
       different repositories?
    4. How many dependencies do the Cargo.lock files have in common?
    5. Why does one package version exist as several build units: another
       toolchain, another profile, another feature set, or only different
       upstream dependencies?
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import defaultdict

DEFAULT_SKIP = {
    ".git", "node_modules", ".cargo", ".rustup", ".npm", ".cache",
    ".Trash", "Library", "__pycache__", ".venv", "venv",
}

# Build-unit file names: libserde-0123456789abcdef.rlib, serde-0123456789abcdef.d, ...
UNIT_RE = re.compile(
    r"^(?:lib)?(?P<name>[A-Za-z0-9_\-]+?)-(?P<hash>[0-9a-f]{16})(?P<ext>\.[A-Za-z0-9]+)?$"
)
# Source paths inside .d files tell us the package, its version and where it came from.
REGISTRY_RE = re.compile(
    r"[\\/]registry[\\/]src[\\/][^\\/]+[\\/]"
    r"(?P<pkg>[^\\/]+?)-(?P<ver>\d+\.\d+\.\d+(?:[-+][^\\/\s]*)?)[\\/]"
)
GIT_RE = re.compile(r"[\\/]git[\\/]checkouts[\\/](?P<repo>[^\\/]+)[\\/](?P<rev>[^\\/\s]+)[\\/]")
BUILD_DIR_RE = re.compile(r"^.+-[0-9a-f]{16}$")
FP_DIR_RE = re.compile(r"^.+-(?P<hash>[0-9a-f]{16})$")

# Section 5 peels the differences between build units of one package in this
# order. A unit is attributed to the first level at which it differs, so the
# rows that function-level sharing could help with are counted conservatively.
CAUSE_LEVELS = [
    ("another toolchain version", lambda fp: (fp.get("rustc"),)),
    ("another target platform or crate kind", lambda fp: (fp.get("compile_kind"), fp.get("target"))),
    ("another profile (optimisation, debug settings)", lambda fp: (fp.get("profile"),)),
    ("another feature set", lambda fp: (fp.get("features"),)),
    ("other compiler flags or configuration",
     lambda fp: (json.dumps(fp.get("rustflags"), sort_keys=True), fp.get("config"))),
]
CAUSE_REST = "only upstream dependencies differ"

LIB_EXTS = {".rlib", ".rmeta", ".a", ".lib"}
DYLIB_EXTS = {".so", ".dylib", ".dll"}
SPLIT_DEBUG_EXTS = {".pdb", ".dwo", ".dwp"}

CAT_LIB = "libraries (rlib, rmeta)"
CAT_DYLIB = "dynamic libraries and proc macros"
CAT_EXE = "executables (incl. test binaries)"
CAT_OBJ = "object files (.o)"
CAT_INCR = "incremental compilation cache"
CAT_DEBUG = "separate debug info files"
CAT_BUILD = "build scripts and their output"
CAT_META = "metadata (fingerprints, .d, ...)"
CAT_DOC = "documentation"
CAT_OTHER = "other"


def human(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024.0 or unit == "TB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0


def pct(part, whole):
    return "%.0f%%" % (100.0 * part / whole) if whole else "n/a"


def log(msg):
    sys.stderr.write(msg + "\n")
    sys.stderr.flush()


# ---------- finding target directories and Cargo.lock files ----------

def looks_like_target_dir(path, names):
    if ".rustc_info.json" in names:
        return True
    if "CACHEDIR.TAG" in names and ("debug" in names or "release" in names):
        try:
            with open(os.path.join(path, "CACHEDIR.TAG"), "r", errors="replace") as f:
                return "cargo" in f.read(400).lower()
        except OSError:
            return False
    return False


def discover(roots, skip):
    targets, lockfiles, errors = [], [], 0
    stack = [os.path.abspath(os.path.expanduser(r)) for r in roots]
    seen = set()
    while stack:
        d = stack.pop()
        try:
            real = os.path.realpath(d)
            if real in seen:
                continue
            seen.add(real)
            with os.scandir(d) as it:
                entries = list(it)
        except OSError:
            errors += 1
            continue
        names = {e.name for e in entries}
        if looks_like_target_dir(d, names):
            targets.append(d)
            continue
        if "Cargo.lock" in names:
            lockfiles.append(os.path.join(d, "Cargo.lock"))
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False) and e.name not in skip:
                    stack.append(e.path)
            except OSError:
                errors += 1
    return sorted(targets), sorted(lockfiles), errors


def repo_group(start_dir):
    """The shared git directory this path belongs to. Worktrees of one repository return the same value."""
    d = os.path.abspath(start_dir)
    for _ in range(40):
        g = os.path.join(d, ".git")
        if os.path.isdir(g):
            return os.path.realpath(g)
        if os.path.isfile(g):
            try:
                with open(g, "r", errors="replace") as f:
                    line = f.readline().strip()
                if line.startswith("gitdir:"):
                    gd = line[len("gitdir:"):].strip()
                    if not os.path.isabs(gd):
                        gd = os.path.join(d, gd)
                    common = os.path.join(gd, "commondir")
                    if os.path.isfile(common):
                        with open(common, "r", errors="replace") as f:
                            c = f.readline().strip()
                        if not os.path.isabs(c):
                            c = os.path.join(gd, c)
                        return os.path.realpath(c)
                    return os.path.realpath(gd)
            except OSError:
                pass
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return "no git repository: " + os.path.abspath(start_dir)


# ---------- scanning one target directory ----------

def categorize(relparts, name, ext, mode):
    if relparts and relparts[0] == "doc":
        return CAT_DOC
    if "incremental" in relparts:
        return CAT_INCR
    if ext in SPLIT_DEBUG_EXTS or any(p.endswith(".dSYM") for p in relparts):
        return CAT_DEBUG
    for i, p in enumerate(relparts[:-1]):
        if p == "build" and i + 1 < len(relparts) - 1 and BUILD_DIR_RE.match(relparts[i + 1]):
            return CAT_BUILD
    if ".fingerprint" in relparts or ext in (".d", ".json", ".timestamp", ".lock"):
        return CAT_META
    if ext in LIB_EXTS:
        return CAT_LIB
    if ext in DYLIB_EXTS:
        return CAT_DYLIB
    if name.endswith(".o"):
        return CAT_OBJ
    if ext == ".exe" or (ext == "" and (mode & 0o111)):
        return CAT_EXE
    return CAT_OTHER


class Scan:
    def __init__(self, want_hash):
        self.want_hash = want_hash
        self.cat_bytes = defaultdict(int)
        self.target_bytes = {}                               # target dir -> bytes on disk
        self.units = defaultdict(lambda: defaultdict(int))   # (name, hash) -> {target index: bytes}
        self.dfile = {}                                      # (name, hash) -> path of its .d file
        self.fpfile = {}                                     # unit hash -> path of its library fingerprint
        self.exe_count = 0
        self.exe_bytes = 0
        self.files_for_hash = []                             # (path, size, build unit)
        self.seen_inodes = set()
        self.unit_inodes = set()
        self.files = 0
        self.errors = 0

    def scan_target(self, tdir, idx):
        total = 0
        base_len = len(tdir.rstrip(os.sep)) + 1
        stack = [tdir]
        while stack:
            d = stack.pop()
            try:
                with os.scandir(d) as it:
                    entries = list(it)
            except OSError:
                self.errors += 1
                continue
            for e in entries:
                try:
                    if e.is_symlink():
                        continue
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    self.errors += 1
                    continue
                # Cargo hard-links final artifacts from deps/ one level up. Count the
                # bytes once, but still register the hashed name as a build unit.
                inode = (st.st_dev, st.st_ino) if st.st_nlink > 1 else None
                first_seen = inode is None or inode not in self.seen_inodes
                if inode is not None:
                    self.seen_inodes.add(inode)
                phys = st.st_blocks * 512 if hasattr(st, "st_blocks") and st.st_blocks else st.st_size
                relparts = e.path[base_len:].split(os.sep)
                name = e.name
                ext = os.path.splitext(name)[1]
                cat = categorize(relparts, name, ext, st.st_mode)
                if first_seen:
                    self.files += 1
                    total += phys
                    self.cat_bytes[cat] += phys
                    if cat == CAT_EXE:
                        self.exe_count += 1
                        self.exe_bytes += phys
                if cat in (CAT_INCR, CAT_BUILD, CAT_DOC, CAT_DEBUG):
                    continue
                if ".fingerprint" in relparts:
                    if name.startswith("lib-") and name.endswith(".json") and len(relparts) >= 2:
                        fm = FP_DIR_RE.match(relparts[-2])
                        if fm:
                            self.fpfile.setdefault(fm.group("hash"), e.path)
                    continue
                m = UNIT_RE.match(name)
                if not m:
                    continue
                key = (m.group("name").replace("-", "_"), m.group("hash"))
                if ext in LIB_EXTS or ext in DYLIB_EXTS:
                    if inode is not None:
                        if inode in self.unit_inodes:
                            continue
                        self.unit_inodes.add(inode)
                    self.units[key][idx] += phys
                    if self.want_hash:
                        self.files_for_hash.append((e.path, st.st_size, key))
                elif ext == ".d":
                    self.dfile.setdefault(key, e.path)
        self.target_bytes[tdir] = total
        return total


def unit_origin(dpath):
    """Where a build unit came from: ('registry', pkg, version), ('git', repo, rev) or ('local', '', '')."""
    try:
        with open(dpath, "r", errors="replace") as f:
            text = f.read(256 * 1024)
    except OSError:
        return ("unknown", "", "")
    m = REGISTRY_RE.search(text)
    if m:
        return ("registry", m.group("pkg"), m.group("ver"))
    m = GIT_RE.search(text)
    if m:
        return ("git", m.group("repo"), m.group("rev"))
    return ("local", "", "")


# ---------- Cargo.lock ----------

def parse_lock(path):
    pkgs = set()
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return pkgs
    for block in text.split("[[package]]")[1:]:
        n = re.search(r'^name\s*=\s*"([^"]+)"', block, re.M)
        v = re.search(r'^version\s*=\s*"([^"]+)"', block, re.M)
        s = re.search(r'^source\s*=\s*"([^"]+)"', block, re.M)
        if n and v and s:      # packages without a source are local, not shared dependencies
            pkgs.add((n.group(1), v.group(1)))
    return pkgs


# ---------- analysis ----------

def analyze_units(scan, target_group):
    """Summarise duplication per build unit. Registry and git dependencies only; local packages are listed apart."""
    origins = {}
    unit_pkg = {}
    dep = {"copies": 0, "units": 0, "bytes": 0, "after_unit_share": 0,
           "within_repo_waste": 0, "cross_repo_waste": 0}
    local = {"copies": 0, "units": 0, "bytes": 0}
    unknown = {"copies": 0, "units": 0, "bytes": 0}
    by_pkg = defaultdict(lambda: {"copies": 0, "units": 0, "bytes": 0,
                                  "after_unit_share": 0, "largest": 0})
    for key, dirs in scan.units.items():
        dpath = scan.dfile.get(key)
        origin = unit_origin(dpath) if dpath else ("unknown", "", "")
        origins[key] = origin
        copies = len(dirs)
        total = sum(dirs.values())
        largest = max(dirs.values())
        bucket = dep if origin[0] in ("registry", "git") else (local if origin[0] == "local" else unknown)
        bucket["copies"] += copies
        bucket["units"] += 1
        bucket["bytes"] += total
        if bucket is not dep:
            continue
        dep["after_unit_share"] += largest
        per_group = defaultdict(lambda: [0, 0])      # repository -> [sum, max]
        for idx, b in dirs.items():
            g = per_group[target_group[idx]]
            g[0] += b
            g[1] = max(g[1], b)
        dep["within_repo_waste"] += sum(g[0] - g[1] for g in per_group.values())
        dep["cross_repo_waste"] += sum(g[1] for g in per_group.values()) - largest
        if origin[0] == "registry":
            pk = (origin[1].replace("-", "_"), origin[2])
        else:
            pk = (key[0], "git:" + origin[2][:8])
        unit_pkg[key] = pk
        p = by_pkg[pk]
        p["copies"] += copies
        p["units"] += 1
        p["bytes"] += total
        p["after_unit_share"] += largest
        p["largest"] = max(p["largest"], largest)
    dep["packages"] = len(by_pkg)
    dep["after_pkg_share"] = sum(p["largest"] for p in by_pkg.values())
    return dep, local, unknown, by_pkg, origins, unit_pkg


def analyze_causes(scan, unit_pkg):
    """Explain why packages have several build units, from Cargo's fingerprint files.

    Returns counts and bytes per cause. The bytes add up to the gap between
    "one copy per build unit" and "one copy per package" for the units that
    have a readable fingerprint.
    """
    units = []                     # (package, bytes of one copy, fingerprint)
    missing = 0
    for key, pk in unit_pkg.items():
        path = scan.fpfile.get(key[1])
        fp = None
        if path:
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    fp = json.load(f)
            except (OSError, ValueError):
                fp = None
        if not isinstance(fp, dict):
            missing += 1
            continue
        units.append((pk, max(scan.units[key].values()), fp))

    def kept(depth):
        """Units and bytes left if units equal on the first `depth` levels were merged."""
        groups = {}
        for pk, size, fp in units:
            prefix = tuple(part for _label, get in CAUSE_LEVELS[:depth] for part in get(fp))
            g = (pk, prefix)
            groups[g] = max(groups.get(g, 0), size)
        return len(groups), sum(groups.values())

    total_units = len(units)
    total_bytes = sum(size for _pk, size, _fp in units)
    rows = []
    prev_units, prev_bytes = kept(0)
    packages = prev_units
    for depth, (label, _get) in enumerate(CAUSE_LEVELS, 1):
        n, b = kept(depth)
        rows.append({"cause": label, "extra_units": n - prev_units, "bytes": b - prev_bytes})
        prev_units, prev_bytes = n, b
    rows.append({"cause": CAUSE_REST, "extra_units": total_units - prev_units, "bytes": total_bytes - prev_bytes})
    return {
        "packages": packages,
        "units": total_units,
        "units_without_fingerprint": missing,
        "extra_units": total_units - packages,
        "extra_bytes": sum(r["bytes"] for r in rows),
        "causes": rows,
    }


def content_duplicates(files):
    """Find byte-identical files. Group by size first; only files of equal size are read."""
    by_size = defaultdict(list)
    for path, size in files:
        if size > 0:
            by_size[size].append(path)
    total = sum(size for _, size in files)
    dup_bytes = 0
    candidates = [(s, lst) for s, lst in by_size.items() if len(lst) > 1]
    todo = sum(s * len(lst) for s, lst in candidates)
    done, last = 0, time.time()
    for size, lst in candidates:
        seen = defaultdict(int)
        for path in lst:
            h = hashlib.blake2b(digest_size=16)
            try:
                with open(path, "rb") as f:
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        h.update(chunk)
            except OSError:
                continue
            seen[h.digest()] += 1
            done += size
            if time.time() - last > 5:
                log("  comparing contents: %s of %s" % (human(done), human(todo)))
                last = time.time()
        dup_bytes += sum((n - 1) * size for n in seen.values() if n > 1)
    return total, dup_bytes


def analyze_locks(lockfiles):
    projects = []
    for lf in lockfiles:
        pkgs = parse_lock(lf)
        if pkgs:
            d = os.path.dirname(lf)
            projects.append((d, repo_group(d), pkgs))
    by_proj = defaultdict(int)
    for _d, _g, pkgs in projects:
        for p in pkgs:
            by_proj[p] += 1
    group_pkgs = defaultdict(set)
    for _d, g, pkgs in projects:
        group_pkgs[g] |= pkgs
    by_group = defaultdict(int)
    for pkgs in group_pkgs.values():
        for p in pkgs:
            by_group[p] += 1
    names_versions = defaultdict(set)
    for (n, v) in by_proj:
        names_versions[n].add(v)
    return {
        "projects": len(projects),
        "repos": len(group_pkgs),
        "distinct_packages": len(by_proj),
        "distinct_names": len(names_versions),
        "names_with_several_versions": sum(1 for vs in names_versions.values() if len(vs) > 1),
        "pairs_by_project": sum(len(p) for _d, _g, p in projects),
        "shared_pairs_by_project": sum(1 for _d, _g, p in projects for x in p if by_proj[x] >= 2),
        "pairs_by_repo": sum(len(p) for p in group_pkgs.values()),
        "shared_pairs_by_repo": sum(1 for p in group_pkgs.values() for x in p if by_group[x] >= 2),
    }


def main():
    ap = argparse.ArgumentParser(description="Measure duplicated Rust build output on this machine (read-only).")
    ap.add_argument("roots", nargs="*", default=["."], help="directories to scan (default: current directory)")
    ap.add_argument("--hash", action="store_true", help="also compare file contents (reads files, slow)")
    ap.add_argument("--top", type=int, default=20, help="list the N most duplicated dependencies (default: 20)")
    ap.add_argument("--json", metavar="FILE", help="also write the result as JSON")
    ap.add_argument("--exclude", action="append", default=[], metavar="NAME",
                    help="directory name to skip; may be repeated")
    ap.add_argument("--no-default-excludes", action="store_true",
                    help="do not skip the default names (%s)" % ", ".join(sorted(DEFAULT_SKIP)))
    args = ap.parse_args()

    skip = set(args.exclude) | (set() if args.no_default_excludes else DEFAULT_SKIP)
    t0 = time.time()
    log("looking for target directories and Cargo.lock files ...")
    targets, lockfiles, derr = discover(args.roots, skip)
    log("found %d target directories and %d Cargo.lock files." % (len(targets), len(lockfiles)))

    scan = Scan(args.hash)
    target_group = {}
    for i, t in enumerate(targets):
        log("  [%d/%d] %s" % (i + 1, len(targets), t))
        scan.scan_target(t, i)
        target_group[i] = repo_group(os.path.dirname(t))

    dep, local, unknown, by_pkg, origins, unit_pkg = analyze_units(scan, target_group)
    causes = analyze_causes(scan, unit_pkg)
    locks = analyze_locks(lockfiles)
    content = None
    if args.hash:
        dep_files = [(p, sz) for p, sz, k in scan.files_for_hash if origins.get(k, ("",))[0] in ("registry", "git")]
        local_files = [(p, sz) for p, sz, k in scan.files_for_hash if origins.get(k, ("",))[0] == "local"]
        log("comparing contents of dependency libraries ...")
        c_dep = content_duplicates(dep_files)
        log("comparing contents of local package libraries ...")
        c_local = content_duplicates(local_files)
        content = {"dependencies": {"lib_bytes": c_dep[0], "duplicate_bytes": c_dep[1]},
                   "local_packages": {"lib_bytes": c_local[0], "duplicate_bytes": c_local[1]}}

    total = sum(scan.target_bytes.values())
    out = sys.stdout.write

    out("\n================ Skiff duplication scan ================\n")
    out("roots: %s\n" % ", ".join(os.path.abspath(os.path.expanduser(r)) for r in args.roots))
    out("%d target directories in %d repositories, %d files, %s on disk\n"
        % (len(targets), len(set(target_group.values())), scan.files, human(total)))

    out("\n-- 1. Where the space goes --\n")
    for cat, b in sorted(scan.cat_bytes.items(), key=lambda kv: -kv[1]):
        out("  %-36s %10s  %4s\n" % (cat, human(b), pct(b, total)))
    out("  %d executables and test binaries, %s.\n" % (scan.exe_count, human(scan.exe_bytes)))
    out("  Note: on Linux, debug info is embedded in libraries and executables by default,\n")
    out("  so it cannot be counted separately.\n")

    out("\n  Largest target directories:\n")
    for t, b in sorted(scan.target_bytes.items(), key=lambda kv: -kv[1])[:10]:
        out("  %10s  %s\n" % (human(b), t))

    out("\n-- 2. Copies of each dependency (registry and git dependencies only) --\n")
    if dep["units"] == 0:
        out("  No dependency build units were recognised. The target directories may be empty,\n")
        out("  or their file naming differs from what this script expects; try --hash.\n")
    else:
        out("  copies on disk:                 %d, %s\n" % (dep["copies"], human(dep["bytes"])))
        out("  distinct build units:           %d\n" % dep["units"])
        out("  distinct packages (name+version): %d\n" % dep["packages"])
        saved_unit = dep["bytes"] - dep["after_unit_share"]
        saved_pkg = dep["bytes"] - dep["after_pkg_share"]
        out("\n  A. Sharing identical build units (crate granularity, possible today):\n")
        out("     saves %s, %s of this part.\n" % (human(saved_unit), pct(saved_unit, dep["bytes"])))
        out("     %d of %d copies are redundant, a hit rate of %s.\n"
            % (dep["copies"] - dep["units"], dep["copies"], pct(dep["copies"] - dep["units"], dep["copies"])))
        out("  B. One copy per package (an upper bound for function-level sharing; not reachable in practice):\n")
        out("     saves %s, %s of this part.\n" % (human(saved_pkg), pct(saved_pkg, dep["bytes"])))
        out("  The gap between A and B is duplication caused by the same package being built\n")
        out("  with different configurations. This script cannot tell how much of that gap\n")
        out("  function-level sharing would recover.\n")

        out("\n-- 3. Where the duplication is (the part that sharing build units would save) --\n")
        out("  between worktrees of the same repository: %s\n" % human(dep["within_repo_waste"]))
        out("  between different repositories:           %s\n" % human(dep["cross_repo_waste"]))

        out("\n-- The %d most duplicated dependencies --\n" % args.top)
        out("  %-34s %6s %6s %10s %14s\n" % ("package", "copies", "units", "on disk", "unit sharing"))
        ranked = sorted(by_pkg.items(), key=lambda kv: -(kv[1]["bytes"] - kv[1]["after_unit_share"]))
        for (name, ver), p in ranked[: args.top]:
            out("  %-34s %6d %6d %10s %14s\n"
                % ((name + " " + ver)[:34], p["copies"], p["units"], human(p["bytes"]),
                   human(p["bytes"] - p["after_unit_share"])))

    out("\n-- Local packages (the workspace's own code) --\n")
    out("  %d copies, %d build units, %s.\n" % (local["copies"], local["units"], human(local["bytes"])))
    out("  Local packages in different worktrees can have the same file name and still differ in\n")
    out("  content: the source may differ, and the artifacts embed each worktree's absolute path.\n")
    out("  They are therefore left out of sections 2 and 3. Use --hash to see how many are identical.\n")
    if unknown["units"]:
        out("  %d more build units have no .d file, so their origin is unknown (%s); they are not counted above.\n"
            % (unknown["units"], human(unknown["bytes"])))

    if content is not None:
        d, l = content["dependencies"], content["local_packages"]
        out("\n-- Content comparison (--hash) --\n")
        out("  dependency libraries: %s, of which %s are byte-identical duplicates (%s).\n"
            % (human(d["lib_bytes"]), human(d["duplicate_bytes"]), pct(d["duplicate_bytes"], d["lib_bytes"])))
        out("  This should be close to A in section 2. A much smaller figure means build units\n")
        out("  with the same name do not have the same content.\n")
        out("  local package libraries: %s, of which %s are byte-identical duplicates (%s).\n"
            % (human(l["lib_bytes"]), human(l["duplicate_bytes"]), pct(l["duplicate_bytes"], l["lib_bytes"])))

    out("\n-- 4. Overlap between Cargo.lock files --\n")
    if locks["projects"] == 0:
        out("  No Cargo.lock with dependencies was found.\n")
    else:
        out("  %d projects in %d repositories\n" % (locks["projects"], locks["repos"]))
        out("  %d distinct packages (name+version); %d distinct names, %d of them in several versions\n"
            % (locks["distinct_packages"], locks["distinct_names"], locks["names_with_several_versions"]))
        out("  by project:    %s of dependencies are also used by at least one other project\n"
            % pct(locks["shared_pairs_by_project"], locks["pairs_by_project"]))
        out("  by repository: %s of dependencies are also used by at least one other repository\n"
            % pct(locks["shared_pairs_by_repo"], locks["pairs_by_repo"]))
        out("  Note: the same version is not the same build configuration (features may differ),\n")
        out("  so this is an upper bound for crate-level sharing.\n")

    out("\n-- 5. Why packages have several build units (dependencies with a fingerprint file) --\n")
    if causes["units"] == 0:
        out("  No fingerprint files were found for dependency build units.\n")
    else:
        out("  %d packages exist as %d build units, %.2f per package.\n"
            % (causes["packages"], causes["units"], causes["units"] / float(causes["packages"])))
        out("  %d units go beyond one per package and hold %s. They split as follows;\n"
            % (causes["extra_units"], human(causes["extra_bytes"])))
        out("  each unit is counted under the first cause in this order that applies to it.\n\n")
        out("  %-48s %8s %7s %10s\n" % ("cause", "units", "share", "bytes"))
        for row in causes["causes"]:
            out("  %-48s %8d %7s %10s\n"
                % (row["cause"], row["extra_units"], pct(row["extra_units"], causes["extra_units"]),
                   human(row["bytes"])))
        out("\n  Units built by another toolchain or for another platform can only be evicted.\n")
        out("  Across profiles the analysis could be shared, the machine code could not.\n")
        out("  Feature sets and upstream differences are where function-level sharing could help.\n")
        if causes["units_without_fingerprint"]:
            out("  %d dependency units have no readable fingerprint and are not included.\n"
                % causes["units_without_fingerprint"])

    if derr or scan.errors:
        out("\n%d directories or files were skipped (permissions or similar).\n" % (derr + scan.errors))
    out("\nfinished in %.1f seconds.\n" % (time.time() - t0))

    if args.json:
        result = {
            "roots": [os.path.abspath(os.path.expanduser(r)) for r in args.roots],
            "target_dirs": [{"path": t, "bytes": scan.target_bytes[t], "repo": target_group[i]}
                            for i, t in enumerate(targets)],
            "total_bytes": total,
            "by_category": dict(scan.cat_bytes),
            "executables": {"count": scan.exe_count, "bytes": scan.exe_bytes},
            "dependencies": dep,
            "local_packages": local,
            "unknown_origin": unknown,
            "top_packages": [
                {"name": n, "version": v, **p}
                for (n, v), p in sorted(by_pkg.items(), key=lambda kv: -kv[1]["bytes"])[:200]
            ],
            "content_check": content,
            "build_unit_causes": causes,
            "lockfiles": locks,
        }
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        log("wrote " + args.json)


if __name__ == "__main__":
    main()
