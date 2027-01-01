#!/usr/bin/env bash
# check --imports contract regression (0.486): module attribute checks are opt-in and require all three:
#   1) default check does not load the import graph: json.nonexistent_attr passes (no false errors on real code;
#      our stdlib signature table is incomplete, enabling it by default would reject unmodelled members like
#      subprocess.check_output / sys.version_info -- measured pass rate 5/20 -> 12/20);
#   2) check --imports fails on the same file with module 'json' has no attribute ...;
#   3) under check --imports the submodule attribute chain os.path.join still resolves (0.484 capability kept).
#
# Usage: check_imports.sh <build_dir> <pyadamas>
set -u
BUILD_DIR=${1:?usage: check_imports.sh <build_dir> <pyadamas>}
PA=${2:?usage: check_imports.sh <build_dir> <pyadamas>}

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export PYADAMAS_CACHE_DIR="$work/cache"
mkdir -p "$work/cache"

cat > "$work/modattr.py" <<'PYEOF'
import json

def main() -> None:
    x: int = json.nonexistent_attr(1)
    print(x)

main()
PYEOF

cat > "$work/ospath.py" <<'PYEOF'
import os

print(os.path.join("a", "b"))
printf_ok: int = 0
PYEOF

fail=0

# 1) default: must pass (module attributes not checked)
if "$PA" check "$work/modattr.py" >"$work/def.log" 2>&1; then
    echo "  default check modattr: passed (ok, no import graph)"
else
    echo "  default check modattr: FAILED (should pass; --imports must stay opt-in)"
    sed -n '1,6p' "$work/def.log"
    fail=1
fi

# 2) --imports: must fail with the module attribute message
if "$PA" check --imports "$work/modattr.py" >"$work/imp.log" 2>&1; then
    echo "  check --imports modattr: PASSED (should fail)"
    fail=1
elif grep -qF "module 'json' has no attribute 'nonexistent_attr'" "$work/imp.log"; then
    echo "  check --imports modattr: rejected (module 'json' has no attribute ...)"
else
    echo "  check --imports modattr: WRONG diagnostic"
    sed -n '1,6p' "$work/imp.log"
    fail=1
fi

# 3) submodule attribute chains still resolve under --imports
if "$PA" check --imports "$work/ospath.py" >"$work/ospath.log" 2>&1; then
    echo "  check --imports os.path chain: passed"
else
    echo "  check --imports os.path chain: FAILED (0.484 regression)"
    sed -n '1,6p' "$work/ospath.log"
    fail=1
fi

# 4) circular imports must terminate (3.13: interface encoding UAF / infinite recursion segfaulted, rc=139).
#    A cycle is legal: either pass or report a type error, never crash.
cat > "$work/cyc_a.py" <<'PYEOF'
import cyc_b

def fact(n: int):
    if n <= 1:
        return 1
    return n * fact(n - 1)

def use() -> int:
    return cyc_b.helper(fact(3))

print(use())
PYEOF

cat > "$work/cyc_b.py" <<'PYEOF'
import cyc_a

def helper(n: int) -> int:
    return n + 1

def depth(n: int):
    if n <= 0:
        return 0
    return 1 + depth(n - 1)
PYEOF

"$PA" check --imports -I "$work" "$work/cyc_a.py" >"$work/cyc.log" 2>&1
cyc_rc=$?
if [ $cyc_rc -ge 1 ] && [ $cyc_rc -le 2 ] && grep -Eiq 'cycl|circular|import' "$work/cyc.log"; then
    echo "  check --imports cyclic import: rejected cleanly (rc=$cyc_rc, ok)"
else
    echo "  check --imports cyclic import: FAILED (rc=$cyc_rc)"
    sed -n '1,6p' "$work/cyc.log"
    fail=1
fi

if [ $fail -ne 0 ]; then
    echo "check --imports 口径回归失败"
    exit 1
fi
echo "check --imports 口径 4/4 通过"