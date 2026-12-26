#!/usr/bin/env bash
# Package management P0 standalone regression (not wired into gate/CTest/tests/run/table)
# Usage: tests/pkg/run.sh <build-dir> <pyadamas binary>
#
# Covers: legacy without manifest, path dependency closure, exact git tag/rev (decentralized URL),
#       pyadamas.lock determinism/relocatability/no absolute paths, strict lock check and diff,
#       ModuleMap compile consumption, module cache invalidation after dep change, common diagnostics.
set -u

if [ $# -lt 2 ]; then
    echo "usage: tests/pkg/run.sh <build-dir> <pyadamas binary>" >&2
    exit 2
fi
BUILD=$1
PY=$2
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT" || exit 1
case "$PY" in
    /*) ;;
    *) PY="$ROOT/$PY" ;;
esac
if [ ! -x "$PY" ]; then
    echo "pkg: pyadamas binary not executable: $PY" >&2
    exit 2
fi

TMPBASE=${TMPDIR:-/tmp}
WORK=$(mktemp -d "$TMPBASE/pyadamas-pkg-XXXXXX") || exit 1
trap 'rm -rf "$WORK"' EXIT
export PYADAMAS_CACHE_DIR="$WORK/modcache"
OUT="$WORK/.out"
ERR="$WORK/.err"

checks=0
fail=0
ok() {
    checks=$((checks + 1))
    printf '  %-58s ok\n' "$1"
}
bad() {
    checks=$((checks + 1))
    fail=1
    printf '  %-58s FAIL\n' "$1"
    shift
    for line in "$@"; do
        printf '      %s\n' "$line"
    done
}

run() {
    "$@" >"$OUT" 2>"$ERR"
    rc=$?
}

expect_exit_ok() {
    if [ "$rc" -eq 0 ]; then
        ok "$1"
    else
        bad "$1" "exit=$rc (want 0)"
        sed -n '1,8p' "$OUT"
        sed -n '1,8p' "$ERR"
    fi
}

expect_ok() {
    if [ "$rc" -eq 0 ] && grep -qF -- "$2" "$OUT"; then
        ok "$1"
    else
        bad "$1" "exit=$rc (want 0)" "stdout must contain: $2"
        sed -n '1,8p' "$OUT"
        sed -n '1,8p' "$ERR"
    fi
}

expect_fail() {
    if [ "$rc" -ne 0 ] && grep -qF -- "$2" "$ERR"; then
        ok "$1"
    else
        bad "$1" "exit=$rc (want nonzero)" "stderr must contain: $2"
        sed -n '1,12p' "$ERR"
    fi
}

expect_grep() {
    if grep -qF -- "$3" "$2" 2>/dev/null; then
        ok "$1"
    else
        bad "$1" "missing: $3" "in: $2"
    fi
}

expect_not_grep() {
    if grep -qE -- "$3" "$2" 2>/dev/null; then
        bad "$1" "unexpected match: $3" "in: $2"
        grep -nE -- "$3" "$2" | head -5
    else
        ok "$1"
    fi
}

# -- 1) no-manifest project: legacy path unchanged ---------------------------------
PLAIN="$WORK/plain"
mkdir -p "$PLAIN/helper"
cat >"$PLAIN/helper/__init__.py" <<'EOF'
def value() -> int:
    return 7
EOF
cat >"$PLAIN/main.py" <<'EOF'
import helper
print(helper.value())
EOF
run "$PY" build "$PLAIN/main.py" -o "$WORK/plain_app"
expect_exit_ok "no-manifest: build"
run "$WORK/plain_app"
expect_ok "no-manifest: run prints 7" "7"
if [ -e "$PLAIN/pyadamas.lock" ]; then
    bad "no-manifest: no lock is created" "unexpected $PLAIN/pyadamas.lock"
else
    ok "no-manifest: no lock is created"
fi
run "$PY" build --locked "$PLAIN/main.py" -o "$WORK/plain_app2"
expect_fail "no-manifest: --locked fails clearly" "needs a pyadamas.toml"
run "$PY" run --locked "$PLAIN/main.py"
expect_fail "no-manifest: run --locked fails clearly" "needs a pyadamas.toml"

# -- 2) path dependency closure + [modules] provider mapping + root local module fallback --------
PROJ="$WORK/proj"
mkdir -p "$PROJ/deps/libfoo/foo" "$PROJ/deps/libbar"
cat >"$PROJ/pyadamas.toml" <<'EOF'
[package]
name = "app"
version = "0.1.0"

[dependencies]
libfoo = { path = "deps/libfoo" }
libbar = { path = "deps/libbar" }

[modules]
localmod = "localmod.py"
EOF
cp "$PROJ/pyadamas.toml" "$WORK/good.toml"
cat >"$PROJ/deps/libfoo/pyadamas.toml" <<'EOF'
[package]
name = "libfoo"
version = "0.2.0"

[modules]
foo = "foo/__init__.py"
"foo.util" = "foo/util.py"
EOF
cat >"$PROJ/deps/libfoo/foo/__init__.py" <<'EOF'
def hello() -> str:
    return "foo"
EOF
cat >"$PROJ/deps/libfoo/foo/util.py" <<'EOF'
def twice(x: int) -> int:
    return x * 2
EOF
cat >"$PROJ/deps/libbar/pyadamas.toml" <<'EOF'
[package]
name = "libbar"
version = "0.3.0"

[dependencies]
libfoo = { path = "../libfoo" }

[modules]
bar = "bar.py"
EOF
cat >"$PROJ/deps/libbar/bar.py" <<'EOF'
def hello() -> str:
    return "bar"
EOF
cat >"$PROJ/localmod.py" <<'EOF'
def value() -> int:
    return 9
EOF
cat >"$PROJ/localplain.py" <<'EOF'
def value() -> int:
    return 10
EOF
cat >"$PROJ/main.py" <<'EOF'
import foo
import foo.util as util
import bar

print(foo.hello(), bar.hello(), util.twice(21))
EOF
cat >"$PROJ/local_entry.py" <<'EOF'
import localmod
import localplain
print(localmod.value() + localplain.value())
EOF

echo "== pkg: path deps / lock / strict / git =="

run "$PY" resolve "$PROJ"
expect_ok "resolve writes the lock" "wrote "
LOCK="$PROJ/pyadamas.lock"
expect_grep "lock: root coordinate" "$LOCK" "root app 0.1.0"
expect_grep "lock: libbar package line" "$LOCK" 'pkg libbar@0.3.0 path="deps/libbar"'
expect_grep "lock: libfoo package line" "$LOCK" 'pkg libfoo@0.2.0 path="deps/libfoo"'
expect_grep "lock: root module mapping" "$LOCK" 'map localmod app "localmod.py"'
expect_grep "lock: module mapping" "$LOCK" 'map foo.util libfoo "foo/util.py"'
expect_grep "lock: transitive dep keeps authored path" "$LOCK" 'dep libbar libfoo path="../libfoo"'
if [ "$(grep -cE '^pkg .* tree=sha256:[0-9a-f]{64}$' "$LOCK")" = 2 ]; then
    ok "lock: every package has a sha256 tree hash"
else
    bad "lock: every package has a sha256 tree hash" "$(grep '^pkg ' "$LOCK")"
fi

run "$PY" build --locked "$PROJ/main.py" -o "$WORK/app"
expect_exit_ok "path dep: --locked build"
run "$WORK/app"
expect_ok "path dep: run prints foo bar 42" "foo bar 42"

# Default (no --locked) also reads the lock strictly; build from another cwd with an absolute entry.
( cd "$WORK" && "$PY" build "$PROJ/main.py" -o "$WORK/app_default" >"$OUT" 2>"$ERR" )
rc=$?
expect_exit_ok "path dep: default strict build from another cwd"
if [ -x "$WORK/app_default" ]; then
    run "$WORK/app_default"
    expect_ok "path dep: binary from another cwd runs" "foo bar 42"
fi

run "$PY" build --locked "$PROJ/local_entry.py" -o "$WORK/local_app"
expect_exit_ok "local modules still resolve by path with a manifest"
run "$WORK/local_app"
expect_ok "local module + mapped root module run" "19"

run "$PY" run --locked "$PROJ/main.py"
expect_ok "run --locked works with manifest" "foo bar 42"

run "$PY" check --locked "$PROJ/main.py"
expect_exit_ok "check --locked works with manifest"
run "$PY" asm --locked "$PROJ/main.py" -o "$WORK/main.s"
expect_exit_ok "asm --locked works with manifest"
run "$PY" deps --locked "$PROJ/main.py"
expect_exit_ok "deps --locked works with manifest"

# -- 3) resolve determinism / relocatable / no absolute paths ------------------------
run "$PY" resolve "$PROJ"
cp "$LOCK" "$WORK/lock.first"
run "$PY" resolve "$PROJ"
cp "$LOCK" "$WORK/lock.second"
if cmp -s "$WORK/lock.first" "$WORK/lock.second"; then
    ok "determinism: two resolves are byte-identical"
else
    bad "determinism: two resolves are byte-identical" "cmp failed"
    diff -u "$WORK/lock.first" "$WORK/lock.second" | head -20
fi
( cd "$PROJ" && "$PY" resolve >"$OUT" 2>"$ERR" )
rc=$?
cp "$LOCK" "$WORK/lock.cwd"
if [ "$rc" -eq 0 ] && cmp -s "$WORK/lock.first" "$WORK/lock.cwd"; then
    ok "determinism: resolve in cwd matches resolve <dir>"
else
    bad "determinism: resolve in cwd matches resolve <dir>" "exit=$rc" "$(sed -n '1,6p' "$ERR")"
fi
run "$PY" resolve --manifest "$PROJ/pyadamas.toml"
cp "$LOCK" "$WORK/lock.flag"
if [ "$rc" -eq 0 ] && cmp -s "$WORK/lock.first" "$WORK/lock.flag"; then
    ok "determinism: resolve --manifest matches resolve <dir>"
else
    bad "determinism: resolve --manifest matches resolve <dir>" "exit=$rc" "$(sed -n '1,6p' "$ERR")"
fi
cp -a "$PROJ" "$WORK/proj-moved"
rm -f "$WORK/proj-moved/pyadamas.lock"
run "$PY" resolve "$WORK/proj-moved"
if cmp -s "$WORK/lock.first" "$WORK/proj-moved/pyadamas.lock"; then
    ok "relocatable: lock is identical after moving the project"
else
    bad "relocatable: lock is identical after moving the project" "cmp failed"
    diff -u "$WORK/lock.first" "$WORK/proj-moved/pyadamas.lock" | head -20
fi
if grep -qF "$WORK" "$LOCK"; then
    bad "portability: lock contains no workdir path" "found $WORK"
else
    ok "portability: lock contains no workdir path"
fi
expect_not_grep "portability: no path starting with /" "$LOCK" 'path="/'
expect_not_grep "portability: no quoted absolute string" "$LOCK" '"/[^"]*"'

# -- 4) strict lock validation and diff ----------------------------------------------
sed 's/version = "0.1.0"/version = "0.2.0"/' "$WORK/good.toml" >"$PROJ/pyadamas.toml"
run "$PY" build --locked "$PROJ/main.py" -o "$WORK/app_stale"
expect_fail "locked: edited root manifest fails" "pyadamas.lock is out of date"
expect_grep "locked: diff names new root" "$ERR" "+ root app 0.2.0"
expect_grep "locked: diff says how to fix" "$ERR" "run 'pyadamas resolve'"
cp "$WORK/good.toml" "$PROJ/pyadamas.toml"

OLD_HASH=$(sed -nE 's/^pkg libfoo@0\.2\.0 .*tree=sha256:([0-9a-f]{64})$/\1/p' "$LOCK")
printf '\n# tampered for pkg test\n' >>"$PROJ/deps/libfoo/foo/util.py"
run "$PY" build --locked "$PROJ/main.py" -o "$WORK/app_tampered"
expect_fail "source edit invalidates the lock" "pyadamas.lock is out of date"
expect_grep "source edit diff shows new tree hash" "$ERR" "tree=sha256:"
run "$PY" resolve "$PROJ"
NEW_HASH=$(sed -nE 's/^pkg libfoo@0\.2\.0 .*tree=sha256:([0-9a-f]{64})$/\1/p' "$LOCK")
if [ -n "$NEW_HASH" ] && [ "$NEW_HASH" != "$OLD_HASH" ]; then
    ok "source edit changes the tree hash"
else
    bad "source edit changes the tree hash" "old=$OLD_HASH new=$NEW_HASH"
fi
run "$PY" build --locked "$PROJ/main.py" -o "$WORK/app_updated"
expect_exit_ok "locked: updated lock builds again"
run "$WORK/app_updated"
expect_ok "locked: updated binary still prints foo bar 42" "foo bar 42"

# Module cache invalidation: after dependency implementation changes (same interface), resolve then build must recompile the module.
cat >"$PROJ/deps/libfoo/foo/util.py" <<'EOF'
def twice(x: int) -> int:
    return x * 3
EOF
run "$PY" resolve "$PROJ"
run "$PY" build --locked "$PROJ/main.py" -o "$WORK/app_changed"
expect_exit_ok "dep change: rebuilt after resolve"
run "$WORK/app_changed"
expect_ok "dep change: module cache invalidated by lock stamp" "foo bar 63"

mv "$LOCK" "$WORK/saved.lock"
run "$PY" build --locked "$PROJ/main.py" -o "$WORK/app_nolock"
expect_fail "locked: missing lock fails" "pyadamas.lock is missing"
mv "$WORK/saved.lock" "$LOCK"

cp "$LOCK" "$WORK/lock.abs"
sed -i 's|path="deps/libfoo"|path="/tmp/libfoo"|' "$WORK/lock.abs"
cp "$WORK/lock.abs" "$LOCK"
run "$PY" build --locked "$PROJ/main.py" -o "$WORK/app_abs"
expect_fail "locked: lock with absolute path is rejected" "must be a relative path"
run "$PY" resolve "$PROJ"

# -- 5) exact git dependency (tag / rev; local repo simulates a decentralized URL) ------
REPO="$WORK/repos/libgit"
mkdir -p "$REPO/gitlib"
cat >"$REPO/pyadamas.toml" <<'EOF'
[package]
name = "libgit"
version = "1.0.0"

[modules]
gitlib = "gitlib/__init__.py"
EOF
cat >"$REPO/gitlib/__init__.py" <<'EOF'
def answer() -> int:
    return 77
EOF
(
    cd "$REPO" || exit 1
    git init -q
    git config user.email "test@example.invalid"
    git config user.name "Test"
    git add -A
    git commit -qm "v1"
    git tag v1.0.0
) || { echo "pkg: cannot create git fixture" >&2; exit 2; }
C1=$(git -C "$REPO" rev-parse HEAD)

GITPROJ="$WORK/gitproj"
mkdir -p "$GITPROJ"
cat >"$GITPROJ/pyadamas.toml" <<'EOF'
[package]
name = "gitapp"
version = "0.1.0"

[dependencies]
libgit = { url = "../repos/libgit", tag = "v1.0.0" }
EOF
cat >"$GITPROJ/main.py" <<'EOF'
import gitlib
print(gitlib.answer())
EOF
run "$PY" resolve "$GITPROJ"
expect_ok "git tag: resolve writes lock" "wrote "
GLOCK="$GITPROJ/pyadamas.lock"
expect_grep "git tag: lock pins tag" "$GLOCK" 'tag="v1.0.0"'
expect_grep "git tag: lock pins commit" "$GLOCK" "commit=$C1"
expect_grep "git tag: lock pins tree hash" "$GLOCK" 'tree=sha256:'
expect_not_grep "git tag: lock has no absolute url" "$GLOCK" 'git="/'
run "$PY" build --locked "$GITPROJ/main.py" -o "$WORK/git_app"
expect_exit_ok "git tag: --locked build"
run "$WORK/git_app"
expect_ok "git tag: run prints 77" "77"
run "$PY" resolve "$GITPROJ"
cp "$GLOCK" "$WORK/glock.first"
run "$PY" resolve "$GITPROJ"
cp "$GLOCK" "$WORK/glock.second"
if cmp -s "$WORK/glock.first" "$WORK/glock.second"; then
    ok "git tag: resolve is deterministic"
else
    bad "git tag: resolve is deterministic" "cmp failed"
fi

# With a fresh cache dir, build --locked fetches only the locked commit and does not re-resolve the tag.
PYADAMAS_CACHE_DIR="$WORK/cache2" "$PY" build --locked "$GITPROJ/main.py" -o "$WORK/git_app2" >"$OUT" 2>"$ERR"
rc=$?
expect_exit_ok "git tag: locked build fetches pinned commit in fresh cache"
if [ -x "$WORK/git_app2" ]; then
    run "$WORK/git_app2"
    expect_ok "git tag: fresh-cache binary runs" "77"
fi

# Exact rev dependency: pin the second commit by rev.
cat >"$REPO/gitlib/__init__.py" <<'EOF'
def answer() -> int:
    return 88
EOF
(
    cd "$REPO" || exit 1
    git add -A
    git commit -qm "v2"
) || { echo "pkg: cannot commit git fixture" >&2; exit 2; }
C2=$(git -C "$REPO" rev-parse HEAD)
cat >"$GITPROJ/pyadamas.toml" <<EOF
[package]
name = "gitapp"
version = "0.1.0"

[dependencies]
libgit = { url = "../repos/libgit", rev = "$C2" }
EOF
run "$PY" resolve "$GITPROJ"
expect_ok "git rev: resolve writes lock" "wrote "
expect_grep "git rev: lock pins commit" "$GLOCK" "commit=$C2"
expect_grep "git rev: lock pins rev" "$GLOCK" "rev=\"$C2\""
run "$PY" build --locked "$GITPROJ/main.py" -o "$WORK/git_rev_app"
expect_exit_ok "git rev: --locked build"
run "$WORK/git_rev_app"
expect_ok "git rev: run prints 88" "88"

# Hand-editing the manifest selector invalidates the lock.
sed 's|rev = ".*"|tag = "v1.0.0"|' "$GITPROJ/pyadamas.toml" >"$WORK/git_changed.toml"
cp "$WORK/git_changed.toml" "$GITPROJ/pyadamas.toml"
run "$PY" build --locked "$GITPROJ/main.py" -o "$WORK/git_stale"
expect_fail "git: changed selector invalidates lock" "pyadamas.lock is out of date"
run "$PY" resolve "$GITPROJ"
run "$PY" build --locked "$GITPROJ/main.py" -o "$WORK/git_tag_app"
expect_exit_ok "git: re-resolve restores lock"
run "$WORK/git_tag_app"
expect_ok "git: re-resolved binary prints 77" "77"

# -- 6) error diagnostics -----------------------------------------------------------
mkdir -p "$WORK/cycle/a" "$WORK/cycle/b"
cat >"$WORK/cycle/pyadamas.toml" <<'EOF'
[package]
name = "cycle_root"
version = "0.1.0"

[dependencies]
a = { path = "a" }
EOF
cat >"$WORK/cycle/a/pyadamas.toml" <<'EOF'
[package]
name = "a"
version = "0.1.0"

[dependencies]
b = { path = "../b" }
EOF
cat >"$WORK/cycle/b/pyadamas.toml" <<'EOF'
[package]
name = "b"
version = "0.1.0"

[dependencies]
a = { path = "../a" }
EOF
run "$PY" resolve "$WORK/cycle"
expect_fail "path dependency cycle fails" "dependency cycle:"

sed 's|libfoo = { path = "deps/libfoo" }|libfoo = { path = "deps/nope" }|' \
    "$WORK/good.toml" >"$PROJ/pyadamas.toml"
run "$PY" resolve "$PROJ"
expect_fail "missing dependency directory fails" "does not exist"
cp "$WORK/good.toml" "$PROJ/pyadamas.toml"

mkdir -p "$PROJ/deps/nolist"
sed '/libbar = { path = "deps\/libbar" }/a nolist = { path = "deps/nolist" }' \
    "$WORK/good.toml" >"$PROJ/pyadamas.toml"
run "$PY" resolve "$PROJ"
expect_fail "dependency without manifest fails" "has no pyadamas.toml"
rm -rf "$PROJ/deps/nolist"
cp "$WORK/good.toml" "$PROJ/pyadamas.toml"

sed 's|bar = "bar.py"|bar = "ghost.py"|' "$PROJ/deps/libbar/pyadamas.toml" >"$WORK/bar.bad"
cp "$PROJ/deps/libbar/pyadamas.toml" "$WORK/bar.good"
cp "$WORK/bar.bad" "$PROJ/deps/libbar/pyadamas.toml"
run "$PY" resolve "$PROJ"
expect_fail "missing module file fails" "was not found in package 'libbar'"
cp "$WORK/bar.good" "$PROJ/deps/libbar/pyadamas.toml"

mkdir -p "$WORK/reserved"
cat >"$WORK/reserved/pyadamas.toml" <<'EOF'
[package]
name = "reserved"
version = "0.1.0"

[modules]
math = "foo.py"
EOF
run "$PY" resolve "$WORK/reserved"
expect_fail "stdlib module name is reserved" "reserved by the standard library"

mkdir -p "$WORK/registry"
cat >"$WORK/registry/pyadamas.toml" <<'EOF'
[package]
name = "registry_user"
version = "0.1.0"

[dependencies]
libreg = { version = "1.0" }
EOF
run "$PY" resolve "$WORK/registry"
expect_fail "version dependency is rejected" "P0 supports path or url"

mkdir -p "$WORK/aliases"
cat >"$WORK/aliases/pyadamas.toml" <<'EOF'
[package]
name = "alias_user"
version = "0.1.0"

[aliases]
json2 = { package = "libfoo", version = "0.2.0" }
EOF
run "$PY" resolve "$WORK/aliases"
expect_fail "[aliases] is rejected" "[aliases] is not supported in P0"

mkdir -p "$WORK/bad"
cat >"$WORK/bad/pyadamas.toml" <<'EOF'
[package]
name = "bad"
version = "0.1.0"
bogus = "x"
EOF
run "$PY" resolve "$WORK/bad"
expect_fail "unknown key is rejected" "unknown key 'bogus'"
expect_grep "unknown key points at line:col" "$ERR" "pyadamas.toml:4:1:"
cat >"$WORK/bad/pyadamas.toml" <<'EOF'
[package]
name = "bad"
version = "0.1.0
EOF
run "$PY" resolve "$WORK/bad"
expect_fail "unterminated string is rejected" "unterminated string"
expect_grep "syntax error points at line:col" "$ERR" "pyadamas.toml:3:11:"

echo
if [ "$fail" -ne 0 ]; then
    echo "pkg: FAILED ($checks checks)"
    exit 1
fi
echo "pkg ok ($checks checks)"
