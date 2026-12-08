#!/bin/sh
# Case 04: four source trees of the same package, each returning a different
# value, built with one shared build directory.
#
# Every tree must run its own value. With Cargo's shared build directory
# (CARGO_BUILD_BUILD_DIR) the builds succeed and the trees can run each other's
# program, because the local package has the same build-unit identity in every
# tree. With separate build directories each tree prints its own value.
#
# Usage: sh demo.sh          (needs a cargo that supports CARGO_BUILD_BUILD_DIR)
# Exit status: 0 if the separate-directory reference is correct. The script
# reports whether sharing reproduced the hazard; it does not fail on it, so it
# keeps passing if a later Cargo fixes the behaviour.
set -eu

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
CARGO=${CARGO:-cargo}

for i in 0 1 2 3; do
    mkdir -p "$work/tree$i/src"
    cat > "$work/tree$i/Cargo.toml" <<EOF
[package]
name = "case04"
version = "0.0.0"
edition = "2021"
publish = false

[workspace]
EOF
    printf 'pub fn value() -> u32 {\n    4%s\n}\n' "$i" > "$work/tree$i/src/lib.rs"
    printf 'fn main() {\n    println!("{}", case04::value());\n}\n' > "$work/tree$i/src/main.rs"
done

build_all() {    # $1 = label, $2 = "shared" or "separate"
    for i in 0 1 2 3; do
        if [ "$2" = shared ]; then build_dir="$work/build-shared"; else build_dir="$work/build-$i"; fi
        (cd "$work/tree$i" && CARGO_BUILD_BUILD_DIR="$build_dir" \
            CARGO_TARGET_DIR="$work/out-$1-$i" "$CARGO" build --quiet)
    done
}

outputs() {      # $1 = label
    result=""
    for i in 0 1 2 3; do
        result="$result $("$work/out-$1-$i/debug/case04")"
    done
    echo "$result" | sed 's/^ //'
}

build_all separate separate
build_all shared shared

separate=$(outputs separate)
shared=$(outputs shared)
echo "expected                  : 40 41 42 43"
echo "separate build directories: $separate"
echo "one shared build directory: $shared"

if [ "$separate" != "40 41 42 43" ]; then
    echo "the reference itself is wrong on this toolchain; please open an issue." >&2
    exit 1
fi
if [ "$shared" = "40 41 42 43" ]; then
    echo "sharing was correct here: this toolchain does not show the hazard."
else
    echo "hazard reproduced: every build succeeded and some trees run another tree's program."
fi
