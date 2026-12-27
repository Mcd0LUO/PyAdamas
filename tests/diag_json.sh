#!/usr/bin/env bash
# P1-3: diagnostic JSON (--json-diagnostics) self-test.
#
# Assertions:
#   1) default-mode check stderr is byte-identical to the golden baseline (default format must not change);
#   2) under --json-diagnostics every stderr line parses with json.loads and has fixed field order;
#      file,line,col,severity,code,message；
#   3) both modes report the same diagnostics (file/line/col/message agree); default mode only adds
#      source snippet lines and the count summary (not emitted in JSON mode);
#   4) lexical/syntax error paths carry codes (E1001/E1002);
#   5) major error families carry codes (P1-C3): undefined name E2001, type mismatch E2002,
#      lowering unsupported E3001; default mode output has no code (byte-for-byte unchanged).
#   6) P2-5: diagnostics without a source location (CLI/arg E4003, manifest E4004, IO E4005) carry
#      a code and file=""/line=col=0 in JSON mode; default-mode text is byte-identical and has no code.
# Usage: bash tests/diag_json.sh [pyadamas path]
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PA=${1:-}
if [ -z "$PA" ]; then
    for cand in "$ROOT/build/lead/pyadamas" "$ROOT/build/dev/pyadamas"; do
        if [ -x "$cand" ]; then PA=$cand; break; fi
    done
fi
if [ -z "$PA" ] || [ ! -x "$PA" ]; then
    echo "diag_json: 找不到可执行文件（用法: bash tests/diag_json.sh <pyadamas>）" >&2
    exit 2
fi

# Relative paths are allowed: we cd into a temp dir later, so normalize PA to an absolute path first.
case "$PA" in
    /*) ;;
    *) PA=$(cd "$(dirname "$PA")" && pwd)/$(basename "$PA") ;;
esac

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
cd "$WORK" || exit 2

# Three error carriers: LexError / ParseError / typecheck Diag
printf 'x = 1 $\n' > lex.py
printf 'x = (1\n' > syn.py
printf 'x: int = "a"\n' > typ.py
printf 'print(undefined_xyz)\n' > undef.py
printf 'x = ...\n' > ell.py
printf 'x = 1 + "a"\n' > op.py
printf 'print(1)\n' > ok.py

fail=0
ok()  { printf '  ok   %s\n' "$1"; }
bad() { printf '  FAIL %s\n' "$1"; fail=1; }

# Default-mode golden: byte-for-byte output of P1 baseline 8344415b. If the default format changes on purpose,
# update this too (this is the anchor that keeps default output from silently changing).
cat > expected_lex.txt <<'GOLDEN'
lex.py:1:7: error: invalid character '$'
      1 | x = 1 $
        |       ^
GOLDEN
cat > expected_syn.txt <<'GOLDEN'
syn.py:2:1: error: expected ')', found 'newline'
GOLDEN
cat > expected_typ.txt <<'GOLDEN'
typ.py:1:1: error: annotated as 'int' but assigned 'str'
      1 | x: int = "a"
        | ^
1 error
GOLDEN

for f in lex syn typ; do
    "$PA" check "$f.py" >/dev/null 2>"$f.err"
    rc=$?
    if [ "$rc" -eq 1 ]; then ok "default $f rc=1"; else bad "default $f rc=$rc (want 1)"; fi
    if cmp -s "$f.err" "expected_$f.txt"; then
        ok "default $f stderr 与基线逐字节相同"
    else
        bad "default $f stderr 变了"
        diff -u "expected_$f.txt" "$f.err" | head -20
    fi
done

# Success path: neither mode writes diagnostics to stderr
"$PA" check ok.py >/dev/null 2>ok.err && [ ! -s ok.err ] \
    && ok "default ok.py 无 stderr" || bad "default ok.py stderr 非空"
"$PA" check --json-diagnostics ok.py >/dev/null 2>okj.err && [ ! -s okj.err ] \
    && ok "json ok.py 无 stderr" || bad "json ok.py stderr 非空"

# JSON mode: line-parsable + field order + same diagnostics as default mode
for f in lex syn typ; do
    "$PA" check --json-diagnostics "$f.py" >/dev/null 2>"$f.json"
    rc=$?
    if [ "$rc" -eq 1 ]; then ok "json $f rc=1"; else bad "json $f rc=$rc (want 1)"; fi
    if python3 - "$f.err" "$f.json" <<'PYCHECK'
import json
import re
import sys

default_lines = open(sys.argv[1], encoding="utf-8").read().splitlines()
json_lines = open(sys.argv[2], encoding="utf-8").read().splitlines()
if not json_lines:
    sys.exit("JSON 模式 stderr 为空")
objs = []
keys = ["file", "line", "col", "severity", "code", "message"]
for n, line in enumerate(json_lines, 1):
    try:
        obj = json.loads(line)
    except Exception as exc:
        sys.exit("第 %d 行不是 JSON: %s: %r" % (n, exc, line))
    if list(obj.keys()) != keys:
        sys.exit("第 %d 行字段/顺序不对: %r" % (n, list(obj.keys())))
    if obj["severity"] != "error":
        sys.exit("第 %d 行 severity 不是 error: %r" % (n, obj["severity"]))
    if not isinstance(obj["line"], int) or not isinstance(obj["col"], int):
        sys.exit("第 %d 行 line/col 不是整数" % n)
    objs.append(obj)
pat = re.compile(r"^(.*):(\d+):(\d+): error: (.*)$")
default_diags = []
for line in default_lines:
    m = pat.match(line)
    if m:
        default_diags.append((m.group(1), int(m.group(2)), int(m.group(3)), m.group(4)))
got = [(o["file"], o["line"], o["col"], o["message"]) for o in objs]
if got != default_diags:
    sys.exit("JSON 诊断与默认模式不一致: JSON=%r default=%r" % (got, default_diags))
PYCHECK
    then
        ok "json $f 可解析/字段稳定/与默认一致"
    else
        bad "json $f 断言失败"
    fi
done

# Codes on lexical/syntax error paths (Diag does not require all of them; only the two filled ones are locked)
python3 - <<'PYCODE' && ok "异常路径 code 已填（E1001/E1002）" || bad "异常路径 code 缺失"
import json
for name, want in (("lex.json", "E1001"), ("syn.json", "E1002")):
    obj = json.loads(open(name, encoding="utf-8").read().splitlines()[0])
    assert obj["code"] == want, (name, obj["code"], want)
PYCODE

# -- P1-C3: codes for the major error families
# Default mode stays byte-identical: codes appear only in JSON mode's code field.
cat > expected_undef.txt <<'GOLDEN'
undef.py:1:7: error: undefined name 'undefined_xyz'
      1 | print(undefined_xyz)
        |       ^
1 error
GOLDEN

"$PA" check undef.py >/dev/null 2>undef.err
rc=$?
if [ "$rc" -eq 1 ] && cmp -s undef.err expected_undef.txt; then
    ok "default undef stderr 与基线逐字节相同"
else
    bad "default undef stderr 变了 (rc=$rc)"
    diff -u expected_undef.txt undef.err | head -20
fi
"$PA" check --json-diagnostics undef.py >/dev/null 2>undef.json
python3 - <<'PYCODE' && ok "类型/名字错误带 code（E2001/E2002）" || bad "类型/名字错误 code 不对"
import json
for name, want in (("undef.json", "E2001"), ("typ.json", "E2002")):
    obj = json.loads(open(name, encoding="utf-8").read().splitlines()[0])
    assert obj["code"] == want, (name, obj["code"], want)
PYCODE

# Lowering path (code generator currently unsupported) only goes through build: default text unchanged, no code,
# JSON mode gives E3001.
PYADAMAS_CACHE_DIR="$WORK/cache" "$PA" build -o "$WORK/ell.bin" "$WORK/ell.py" \
    >/dev/null 2>ell.err
rc=$?
if [ "$rc" -eq 1 ] &&
    grep -q "Ellipsis is not supported by the code generator" ell.err &&
    ! grep -q "E3001" ell.err; then
    ok "default build 降级错文本不变且不带 code"
else
    bad "default build 降级错输出异常 (rc=$rc)"
    head -5 ell.err
fi
PYADAMAS_CACHE_DIR="$WORK/cache" "$PA" build --json-diagnostics \
    -o "$WORK/ell.bin" "$WORK/ell.py" >/dev/null 2>ell.json
rc=$?
python3 - <<'PYCODE' && ok "降级错带 code E3001" || bad "降级错 code 不对"
import json
obj = json.loads(open("ell.json", encoding="utf-8").read().splitlines()[0])
assert obj["code"] == "E3001", (obj["code"], "E3001")
PYCODE
if [ "$rc" -eq 1 ]; then ok "json build ell rc=1"; else bad "json build ell rc=$rc (want 1)"; fi

# Operand type error (binary op predicate) is also a type family: E2002, and default output has no code.
"$PA" check op.py >/dev/null 2>op.err
rc=$?
if [ "$rc" -eq 1 ] &&
    grep -q "unsupported operand type(s) for +:" op.err &&
    ! grep -q "E2002" op.err; then
    ok "default check 操作数类型错文本不变且不带 code"
else
    bad "default check 操作数类型错输出异常 (rc=$rc)"
    head -5 op.err
fi
"$PA" check --json-diagnostics op.py >/dev/null 2>op.json
python3 - <<'PYCODE' && ok "操作数类型错带 code E2002" || bad "操作数类型错 code 不对"
import json
obj = json.loads(open("op.json", encoding="utf-8").read().splitlines()[0])
assert obj["code"] == "E2002", (obj["code"], "E2002")
PYCODE

# The build path also goes through the unified report(): stderr only has diagnostic JSON lines
export PYADAMAS_CACHE_DIR="$WORK/cache"
"$PA" build --json-diagnostics -o "$WORK/typ.bin" "$WORK/typ.py" >/dev/null 2>build.json
rc=$?
if [ "$rc" -eq 1 ]; then ok "json build rc=1"; else bad "json build rc=$rc (want 1)"; fi
python3 - <<'PYBUILD' && ok "json build stderr 全行可解析" || bad "json build stderr 解析失败"
import json
lines = open("build.json", encoding="utf-8").read().splitlines()
assert lines, "build JSON 模式 stderr 为空"
keys = ["file", "line", "col", "severity", "code", "message"]
for n, line in enumerate(lines, 1):
    obj = json.loads(line)
    assert list(obj.keys()) == keys, (n, list(obj.keys()))
    assert obj["file"].endswith("typ.py"), (n, obj["file"])
PYBUILD

# -- P2-5: codes for source-less diagnostics (CLI/args, manifest, IO)
# Convention: source-less diagnostics have file="" and line/col 0; default mode is byte-identical.
# CLI argument error (E4003). --json-diagnostics is intentionally placed after the bad option: main
# pre-scans the flag before parse_options, so parse-stage errors are JSON too.
cat > expected_cli.txt <<'GOLDEN'
error: invalid optimization level '9' (expected 0,1,2)
GOLDEN
"$PA" check --opt=9 typ.py >/dev/null 2>cli.err
rc=$?
if [ "$rc" -eq 2 ] && cmp -s cli.err expected_cli.txt; then
    ok "default CLI 参数错 stderr 与基线逐字节相同（rc=2）"
else
    bad "default CLI 参数错输出异常 (rc=$rc)"
    diff -u expected_cli.txt cli.err | head -10
fi
"$PA" check --opt=9 --json-diagnostics typ.py >/dev/null 2>cli.json
rc=$?
python3 - <<'PYCODE' && ok "CLI 参数错带 code E4003（预扫描生效/字段稳定）" || bad "CLI 参数错 code 不对"
import json
lines = open("cli.json", encoding="utf-8").read().splitlines()
assert len(lines) == 1, lines
obj = json.loads(lines[0])
assert list(obj.keys()) == ["file", "line", "col", "severity", "code", "message"], list(obj.keys())
assert (obj["file"], obj["line"], obj["col"]) == ("", 0, 0), obj
assert obj["code"] == "E4003", (obj["code"], "E4003")
assert obj["message"] == "invalid optimization level '9' (expected 0,1,2)", obj["message"]
PYCODE
if [ "$rc" -eq 2 ]; then ok "json CLI 参数错 rc=2"; else bad "json CLI 参数错 rc=$rc (want 2)"; fi

# IO error (E4005): even the input file cannot be opened, no source location.
"$PA" check --json-diagnostics no_such_file_xyz.py >/dev/null 2>io.json
python3 - <<'PYCODE' && ok "IO 错带 code E4005" || bad "IO 错 code 不对"
import json
obj = json.loads(open("io.json", encoding="utf-8").read().splitlines()[0])
assert obj["code"] == "E4005", (obj["code"], "E4005")
assert obj["file"] == "" and obj["line"] == 0, obj
PYCODE

# Manifest parse error (E4004): has a real source location; default output has no code, JSON carries code.
mkdir -p proj
printf '[package\n' > proj/pyadamas.toml
printf 'x = 1\n' > proj/m.py
( cd proj && "$PA" resolve >/dev/null 2>../man.err )
rc=$?
if [ "$rc" -eq 1 ] && grep -q ':1:1: error: unterminated table header' man.err &&
    ! grep -q 'E4004' man.err; then
    ok "default 清单解析错文本不变且不带 code"
else
    bad "default 清单解析错输出异常 (rc=$rc)"
    head -3 man.err
fi
( cd proj && "$PA" resolve --json-diagnostics >/dev/null 2>../man.json )
python3 - <<'PYCODE' && ok "清单解析错带 code E4004" || bad "清单解析错 code 不对"
import json
obj = json.loads(open("man.json", encoding="utf-8").read().splitlines()[0])
assert obj["code"] == "E4004", (obj["code"], "E4004")
assert obj["file"].endswith("pyadamas.toml"), obj
assert obj["message"] == "unterminated table header", obj["message"]
PYCODE

exit $fail
