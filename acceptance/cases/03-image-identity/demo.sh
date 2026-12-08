#!/bin/sh
# Case 03: build one object file, link it statically and dynamically, and show
# that the program observes a different owning image in each case.
# Usage: sh demo.sh        (needs a C compiler; Linux or macOS)
set -eu

here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"

CC=${CC:-cc}
case "$(uname -s)" in
    Darwin) lib=libowner.dylib; dl="" ;;
    *)      lib=libowner.so;    dl="-ldl" ;;
esac

# One object file, used for both links.
$CC -c -fPIC "$here/owner.c" -o owner.o

$CC "$here/main.c" owner.o $dl -o static_demo
$CC -shared owner.o $dl -o "$lib"
$CC "$here/main.c" -L. -lowner -Wl,-rpath,"$work" $dl -o dynamic_demo

static_owner=$(./static_demo)
dynamic_owner=$(./dynamic_demo)

echo "static link : code believes it lives in $static_owner"
echo "dynamic link: code believes it lives in $dynamic_owner"

if [ "$static_owner" = "static_demo" ] && [ "$dynamic_owner" = "$lib" ]; then
    echo "as expected: the same object file observes a different image under each link mode."
else
    echo "unexpected result on this platform; please open an issue with the output above." >&2
    exit 1
fi
