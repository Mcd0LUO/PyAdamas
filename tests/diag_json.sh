#!/usr/bin/env bash
# P1-3：诊断 JSON（--json-diagnostics）自检。
#
# 断言：
#   1) 默认模式 check 的 stderr 与基线 golden 逐字节相同（默认格式不能变）；
#   2) --json-diagnostics 下 stderr 每一行都可 json.loads，字段顺序固定为
#      file,line,col,severity,code,message；
#   3) 两种模式报告的是同一批诊断（file/line/col/message 一致），默认模式
#      额外多出的只有源码片段行与计数摘要（JSON 模式不输出）；
#   4) 词法/语法异常路径的 code 已填（E1001/E1002）。
# 用法：bash tests/diag_json.sh [pyadamas 路径]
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

# 允许传相对路径：后面会 cd 进临时目录，先把 PA 归一成绝对路径。
case "$PA" in
    /*) ;;
    *) PA=$(cd "$(dirname "$PA")" && pwd)/$(basename "$PA") ;;
esac

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
cd "$WORK" || exit 2

# 三个错误载体：LexError / ParseError / typecheck Diag
printf 'x = 1 $\n' > lex.py
printf 'x = (1\n' > syn.py
printf 'x: int = "a"\n' > typ.py
printf 'print(1)\n' > ok.py

fail=0
ok()  { printf '  ok   %s\n' "$1"; }
bad() { printf '  FAIL %s\n' "$1"; fail=1; }

# 默认模式 golden：P1 基线 8344415b 的逐字节输出。默认格式若有意改变，
# 必须同步改这里（这就是「默认输出不能悄悄变」的锚点）。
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

# 成功路径：两种模式都不往 stderr 写诊断
"$PA" check ok.py >/dev/null 2>ok.err && [ ! -s ok.err ] \
    && ok "default ok.py 无 stderr" || bad "default ok.py stderr 非空"
"$PA" check --json-diagnostics ok.py >/dev/null 2>okj.err && [ ! -s okj.err ] \
    && ok "json ok.py 无 stderr" || bad "json ok.py stderr 非空"

# JSON 模式：逐行可解析 + 字段顺序 + 与默认模式同一批诊断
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

# 词法/语法异常路径的 code（Diag 未要求全量填，这里只锁已填的两类）
python3 - <<'PYCODE' && ok "异常路径 code 已填（E1001/E1002）" || bad "异常路径 code 缺失"
import json
for name, want in (("lex.json", "E1001"), ("syn.json", "E1002")):
    obj = json.loads(open(name, encoding="utf-8").read().splitlines()[0])
    assert obj["code"] == want, (name, obj["code"], want)
PYCODE

# build 路径也走统一 report()：stderr 只有诊断 JSON 行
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

exit $fail
