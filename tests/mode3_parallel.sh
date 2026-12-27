#!/usr/bin/env bash
# tests/mode3_parallel.sh -- PYADAMAS_JOBS_EMIT=3 (two front rounds merged + lower/codegen/as in parallel)
#
# Coverage:
#   1) xmod_getattr / xmod_getattribute / xmod_setattr: default vs mode3 behavior matches;
#      mode3 JOBS=1 and JOBS=8 emit byte-identical module assembly, and two independent runs agree;
#      the mode3 audit no longer reports lower-only needs_dict writes (novel_lower_events==0).
#   2) cross-module setattr (defining module did not enable dict): the path that panics at runtime under serial,
#      mode3 merges and converges to correct output (P3 section 2c documented allowed difference; only mode3 correctness asserted here).
#   3) lower-only writes (fallback for missing attribute reads of open imported classes): mode3's first probe merges the need
#      into the merge set; the second-round lower write point already sees 1 (the defining module layout has a dict slot), output
#      matches default, and no fallback to serial is triggered.
#   4) full tests/modules behavior sweep (skipped by --quick): default vs mode3 output/exit code match.
#
# Usage:
#   bash tests/mode3_parallel.sh [compiler path] [--quick|--bench]
#   compiler defaults to build/lead/pyadamas; --quick runs only 1+2+3;
#   --bench also runs a mode3 JOBS=1 vs JOBS=8 wall-clock comparison on heavy corpus (min-of-5).
set -uo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
BIN=$ROOT/build/lead/pyadamas
QUICK=0
BENCH=0
for a in "$@"; do
    case "$a" in
        --quick) QUICK=1 ;;
        --bench) BENCH=1 ;;
        -*) echo "mode3_parallel: 未知参数 $a" >&2; exit 2 ;;
        *) BIN=$a ;;
    esac
done
[ -x "$BIN" ] || { echo "mode3_parallel: 编译器不存在: $BIN" >&2; exit 2; }
TMP=$(mktemp -d "${TMPDIR:-/tmp}/pya-mode3.XXXXXX") || exit 2
trap 'rm -rf "$TMP"' EXIT
FAIL=0
pass() { printf '  ok    %s\n' "$*"; }
bad()  { printf '  FAIL  %s\n' "$*"; FAIL=1; }
note() { printf '  ..    %s\n' "$*"; }

# do_build <tag> <main.py> <cache> [jobs] [emit] [extra env...]
#   output $TMP/bin-<tag>; compile stdout/stderr go to $TMP/{out,err}-<tag>.
do_build() {
    local tag=$1 main=$2 cache=$3 jobs=${4:-} emit=${5:-}
    shift 5 2>/dev/null || true
    local -a envv=("PYADAMAS_CACHE_DIR=$cache")
    [ -n "$jobs" ] && envv+=("PYADAMAS_JOBS=$jobs")
    [ -n "$emit" ] && envv+=("PYADAMAS_JOBS_EMIT=$emit")
    env "${envv[@]}" "$@" "$BIN" build --rebuild -o "$TMP/bin-$tag" "$main" \
        >"$TMP/out-$tag" 2>"$TMP/err-$tag"
}

# do_run <tag>: run the compiled artifact, stdout to $TMP/run-<tag>.txt, return the program exit code.
do_run() {
    local tag=$1
    : >"$TMP/run-$tag.txt"
    [ -x "$TMP/bin-$tag" ] || return 127
    "$TMP/bin-$tag" >"$TMP/run-$tag.txt" 2>"$TMP/run-$tag.err"
}

asm_hash() { # <cache> <tag>: manifest of module assembly content hashes
    ( cd "$1" && find . -name mod.s -print0 2>/dev/null | sort -z |
      xargs -0 -r sha256sum ) >"$TMP/asm-$2.txt" 2>/dev/null
}

asm_eq() { # <tagA> <tagB> <description>
    if cmp -s "$TMP/asm-$1.txt" "$TMP/asm-$2.txt"; then pass "$3"; else
        bad "$3"; diff "$TMP/asm-$1.txt" "$TMP/asm-$2.txt" | head -8 >&2; fi
}

out_eq() { # <tagA> <tagB> <description>
    if cmp -s "$TMP/run-$1.txt" "$TMP/run-$2.txt"; then pass "$3"; else
        bad "$3"; diff "$TMP/run-$1.txt" "$TMP/run-$2.txt" | head -8 >&2; fi
}

audit_ok() { # <log> <description>: novel_lower_events==0 (no lower-only missed writes after mode3 two-round merge)
    # Note: the decision only requires novel_lower_events==0; verdict may be INCONCLUSIVE (when the corpus
    # does not trigger needs_dict writes at all, the audit cannot say PASS, which is also 'no violation').
    local json
    json=$(python3 "$ROOT/tools/audit_dict_writes.py" --json "$1" 2>/dev/null) || true
    if [ -n "$json" ] && printf '%s' "$json" |
        python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d["novel_lower_events"]==0 and d["verdict"]!="FAIL" else 1)'; then
        pass "$2"; else bad "$2"; fi
}

echo "== 1) xmod 动态属性：默认 vs mode3（行为 + 汇编确定性 + 审计）=="
for name in xmod_getattr xmod_getattribute xmod_setattr; do
    d=$ROOT/tests/modules/$name
    [ -f "$d/main.py" ] || { note "跳过不存在的 $name"; continue; }
    do_build "$name-def" "$d/main.py" "$TMP/cache-$name-def" "" "" || { bad "$name: 默认编译失败"; continue; }
    do_build "$name-m3s" "$d/main.py" "$TMP/cache-$name-m3s" "" 3 || { bad "$name: mode3 串行编译失败"; continue; }
    do_build "$name-m3a" "$d/main.py" "$TMP/cache-$name-m3a" 8 3 || { bad "$name: mode3 并行编译失败"; continue; }
    do_build "$name-m3b" "$d/main.py" "$TMP/cache-$name-m3b" 8 3 || { bad "$name: mode3 并行第二次编译失败"; continue; }
    do_run "$name-def"; def_rc=$?
    do_run "$name-m3s"; m3s_rc=$?
    do_run "$name-m3a"; m3a_rc=$?
    do_run "$name-m3b"; m3b_rc=$?
    [ "$def_rc" = "$m3a_rc" ] && [ "$m3s_rc" = "$m3a_rc" ] && [ "$m3a_rc" = "$m3b_rc" ] \
        && pass "$name: 退出码一致（$def_rc）" || bad "$name: 退出码 def=$def_rc m3s=$m3s_rc m3a=$m3a_rc m3b=$m3b_rc"
    out_eq "$name-def" "$name-m3a" "$name: 默认 vs mode3(J=8) 输出逐字节一致"
    out_eq "$name-m3a" "$name-m3b" "$name: mode3 两次运行输出一致"
    asm_hash "$TMP/cache-$name-m3a" "$name-m3a"
    asm_hash "$TMP/cache-$name-m3b" "$name-m3b"
    asm_hash "$TMP/cache-$name-m3s" "$name-m3s"
    asm_eq "$name-m3a" "$name-m3b" "$name: mode3 两次运行 asm 逐字节一致"
    asm_eq "$name-m3s" "$name-m3a" "$name: mode3 JOBS=1 vs JOBS=8 asm 逐字节一致"
    asm_hash "$TMP/cache-$name-def" "$name-def"
    asm_eq "$name-def" "$name-m3s" "$name: 默认 vs mode3 asm 逐字节一致（本用例需 no-op 合并）"
    log=$TMP/audit-$name.log
    rm -f "$log"
    do_build "$name-audit" "$d/main.py" "$TMP/cache-$name-audit" 8 3 \
        PYADAMAS_AUDIT_DICT_WRITES="$log" || { bad "$name: 审计编译失败"; continue; }
    audit_ok "$log" "$name: mode3 无 lower-only needs_dict 漏写（novel_lower_events=0）"
done

echo "== 2) 跨模块 setattr：串行 panic 路径，mode3 应正确（§2c）=="
SD=$TMP/synth-setattr
mkdir -p "$SD"
cat >"$SD/defmod.py" <<'PY'
# 定义模块**自己**不开 dict：导入方的 setattr 在串行路径回传不到定义模块布局，
# 运行期 pa_attr_set panic。mode3 全局合并后定义模块布局含 dict 槽。
class Store:
    def __init__(self, tag: int) -> None:
        self.tag: int = tag


def make(tag: int) -> Store:
    return Store(tag)
PY
cat >"$SD/main.py" <<'PY'
import defmod

s = defmod.make(1)
print(s.tag)
setattr(s, "x", 5)
print(getattr(s, "x", -1))
s.y = 9
print(getattr(s, "y", -1))
PY
do_build setattr-def "$SD/main.py" "$TMP/cache-setattr-def" "" "" && do_run setattr-def; def_rc=$?
do_build setattr-m3a "$SD/main.py" "$TMP/cache-setattr-m3a" 8 3 && do_run setattr-m3a; m3a_rc=$?
do_build setattr-m3b "$SD/main.py" "$TMP/cache-setattr-m3b" 8 3 && do_run setattr-m3b; m3b_rc=$?
printf "1\n5\n9\n" >"$TMP/run-setattr-expect.txt"
if [ "$m3a_rc" = 0 ] && [ "$m3b_rc" = 0 ] && cmp -s "$TMP/run-setattr-m3a.txt" "$TMP/run-setattr-expect.txt"; then
    pass "mode3 输出 1/5/9（跨模块 setattr 正确）"
else
    bad "mode3 跨模块 setattr 失败：rc=$m3a_rc/$m3b_rc out=$(tr '\n' ',' <"$TMP/run-setattr-m3a.txt" 2>/dev/null)"
fi
out_eq setattr-m3a setattr-m3b "跨模块 setattr：mode3 两次运行输出一致"
asm_hash "$TMP/cache-setattr-m3a" setattr-m3a
asm_hash "$TMP/cache-setattr-m3b" setattr-m3b
asm_eq setattr-m3a setattr-m3b "跨模块 setattr：mode3 两次运行 asm 逐字节一致"
if [ "$def_rc" != 0 ]; then
    note "串行默认按预期 panic（rc=$def_rc，P3 §2c 已知差异，允许）"
else
    note "串行默认未 panic（rc=0，输出与 CPython 可能不同；不影响 mode3 断言）"
fi

echo "== 3) lower-only 写：open 导入类的缺失属性读回退（两轮 front 合并）=="
LD=$TMP/synth-loweronly
mkdir -p "$LD"
cat >"$LD/defmod.py" <<'PY'
def _base() -> unknown:
    return 0


# unknown 类型的基类 -> 类 open（成员表不完整，前端放行缺失属性读，不写 dict）
class Proxy(_base()):
    def __init__(self, x: int) -> None:
        self.x: int = x


def make(v: int) -> Proxy:
    return Proxy(v)
PY
cat >"$LD/main.py" <<'PY'
import defmod

p = defmod.make(3)
print(p.x)
print(p.missing)
p.missing = 7
print(p.missing)
print(p.other + 1)
PY
do_build loweronly-def "$LD/main.py" "$TMP/cache-loweronly-def" "" "" || { bad "lower-only 场景：默认编译失败"; lo_def_rc=99; }
as_hash_placeholder=1
asm_hash "$TMP/cache-loweronly-def" loweronly-def
do_run loweronly-def; lo_def_rc=$?
log=$TMP/audit-loweronly.log
rm -f "$log"
do_build loweronly-m3 "$LD/main.py" "$TMP/cache-loweronly-m3" 8 3 PYADAMAS_AUDIT_DICT_WRITES="$log" || bad "lower-only 场景：mode3 编译失败"
do_run loweronly-m3; lo_m3_rc=$?
# CPython semantics: unknown base on Proxy -> dynamic instance attributes available; missing read gives 0, write-then-read gives 7.
printf "3\n0\n7\n1\n" >"$TMP/run-loweronly-expect.txt"
if [ "$lo_m3_rc" = 0 ] && cmp -s "$TMP/run-loweronly-m3.txt" "$TMP/run-loweronly-expect.txt"; then
    pass "lower-only 场景：mode3 输出 3/0/7/7/1（两轮合并后动态属性可用）"
else
    bad "lower-only 场景：mode3 输出不符：rc=$lo_m3_rc out=$(tr '\n' ',' <"$TMP/run-loweronly-m3.txt" 2>/dev/null)"
fi
if [ "$lo_def_rc" != 0 ] && grep -q "without dynamic attributes" "$TMP/run-loweronly-def.err"; then
    note "串行默认运行期 panic（无 dict 槽，rc=$lo_def_rc，P3 §2c 已知差异，允许）"
else
    bad "lower-only 场景：默认串行路径应命中「without dynamic attributes」panic（实测 rc=$lo_def_rc）"
fi
if [ -f "$log" ] && awk -F'\t' '$13=="lower:expr:attr-store-fallback" && $7==1' "$log" | grep -q .; then
    pass "lower-only 写：mode3 第二轮 lower 的 store-fallback 写前旧值已为 1（需求已合并）"
else
    bad "lower-only 写：mode3 日志里没有「写前旧值=1」的 lower:expr:attr-store-fallback 事件"
fi
if grep -q "fallback to serial" "$TMP/err-loweronly-m3"; then
    bad "lower-only 场景不应触发串行回退"
else
    pass "lower-only 场景未触发串行回退（需求在第一轮探测中已覆盖）"
fi
asm_hash "$TMP/cache-loweronly-m3" loweronly-m3
do_build loweronly-m3b "$LD/main.py" "$TMP/cache-loweronly-m3b" 8 3 && do_run loweronly-m3b
asm_hash "$TMP/cache-loweronly-m3b" loweronly-m3b
out_eq loweronly-m3 loweronly-m3b "lower-only 场景：mode3 两次运行输出一致"
asm_eq loweronly-m3 loweronly-m3b "lower-only 场景：mode3 两次运行 asm 逐字节一致"
if [ -s "$TMP/asm-loweronly-def.txt" ] && ! cmp -s "$TMP/asm-loweronly-def.txt" "$TMP/asm-loweronly-m3.txt"; then
    pass "lower-only 场景：mode3 定义模块布局含 dict 槽（asm 与串行默认不同，属允许差异）"
else
    bad "lower-only 场景：mode3 asm 与串行默认相同（需求没有回传到定义模块布局）"
fi

if [ "$QUICK" = 0 ]; then
    echo "== 4) tests/modules 全量行为扫（默认 vs mode3）=="
    n=0; badn=0
    for d in "$ROOT"/tests/modules/*/; do
        [ -f "$d/main.py" ] || continue
        name=$(basename "$d")
        if ! do_build "sw-$name-def" "$d/main.py" "$TMP/cache-sw-$name-def" "" ""; then
            note "$name: 默认构建失败（跳过，套件本身会覆盖）"; continue
        fi
        do_run "sw-$name-def"; drc=$?
        if ! do_build "sw-$name-m3" "$d/main.py" "$TMP/cache-sw-$name-m3" 8 3; then
            bad "$name: mode3 构建失败"; badn=$((badn+1)); continue
        fi
        do_run "sw-$name-m3"; mrc=$?
        if [ "$drc" != "$mrc" ] || ! cmp -s "$TMP/run-sw-$name-def.txt" "$TMP/run-sw-$name-m3.txt"; then
            bad "$name: 默认与 mode3 行为不一致（rc $drc vs $mrc）"
            badn=$((badn+1))
        fi
        n=$((n+1))
    done
    [ "$badn" = 0 ] && pass "tests/modules 全量 $n 个用例默认与 mode3 行为一致" \
        || bad "tests/modules 全量 $n 个用例中 $badn 个不一致"
fi

if [ "$BENCH" = 1 ]; then
    echo "== 5) heavy 语料：mode3 JOBS=1 vs JOBS=8 墙钟（min-of-5）=="
    HB=$TMP/heavy
    mkdir -p "$HB"
    cat >"$HB/base.py" <<'PY'
class Base:
    def __init__(self, v: int) -> None:
        self.v: int = v

    def get(self) -> int:
        return self.v
PY
    i=0
    : >"$HB/main.py"
    while [ "$i" -lt 64 ]; do
        mod=$(printf 'heavy_%02d' "$i")
        f=$HB/$mod.py
        {
            echo "import base"
            echo
            c=0
            while [ "$c" -lt 12 ]; do
                echo "class C$c(base.Base):"
                echo "    def __init__(self, v: int) -> None:"
                echo "        self.v = v"
                echo
                echo "    def m0(self, a: int, b: int) -> int:"
                echo "        t: int = 0"
                echo "        for k in range(4):"
                echo "            t += a * b + self.v + k"
                echo "        return t"
                echo
                echo "    def m1(self, x: int) -> int:"
                echo "        return self.m0(x, x + 1) + 1"
                echo
                c=$((c+1))
            done
            c=0
            while [ "$c" -lt 12 ]; do
                echo "def f$c(a: int) -> int:"
                echo "    o = C$c(a)"
                echo "    t: int = 0"
                echo "    for k in range(3):"
                echo "        t += o.m1(a + k)"
                echo "    return t"
                echo
                c=$((c+1))
            done
            echo "print(f0($i))"
        } >"$f"
        echo "import $mod" >>"$HB/main.py"
        i=$((i+1))
    done
    cat >>"$HB/main.py" <<'PY'

print(heavy_00.f0(1))
# 触发一次跨模块 needs_dict 需求 -> mode3 走「两轮 front + 全局合并」，
# 使 bench 覆盖 lower/codegen/as 并行路径（而不是无需求快路径）。
import base
_b = base.Base(1)
setattr(_b, "zz", 2)
print(getattr(_b, "zz", -1))
PY
    bench_run() { # <jobs> <tag>: wall-clock milliseconds of one cold-cache build
        local jobs=$1 tag=$2
        local cache=$TMP/cache-bench-$tag
        rm -rf "$cache"
        local t0 t1
        t0=$(date +%s%N)
        env PYADAMAS_CACHE_DIR="$cache" PYADAMAS_JOBS="$jobs" PYADAMAS_JOBS_EMIT=3 \
            "$BIN" build --rebuild -o "$TMP/bin-bench-$tag" "$HB/main.py" \
            >"$TMP/bench-$tag.out" 2>"$TMP/bench-$tag.err" || { echo -1; return; }
        t1=$(date +%s%N)
        echo $(( (t1 - t0) / 1000000 ))
    }
    best1=999999; best8=999999
    for rep in 1 2 3 4 5; do
        t=$(bench_run 1 "j1-$rep"); [ "$t" -lt "$best1" ] && best1=$t
        t=$(bench_run 8 "j8-$rep"); [ "$t" -lt "$best8" ] && best8=$t
    done
    echo "  mode3 JOBS=1: ${best1} ms（min-of-5）"
    echo "  mode3 JOBS=8: ${best8} ms（min-of-5）"
    if [ "$best1" -lt 0 ] || [ "$best8" -lt 0 ]; then
        bad "heavy bench：构建失败（见 $TMP/bench-*.err）"
    else
        gain=$(( (best1 - best8) * 100 / (best1 > 0 ? best1 : 1) ))
        if [ "$best8" -lt "$best1" ] && [ "$gain" -ge 5 ]; then
            pass "heavy bench：mode3 并行有收益（${gain}%：${best1} -> ${best8} ms）"
        else
            bad "heavy bench：mode3 并行无显著收益（${best1} vs ${best8} ms，${gain}%）"
        fi
    fi
fi

echo
if [ "$FAIL" = 0 ]; then
    echo "mode3_parallel: PASS"
else
    echo "mode3_parallel: FAIL"
fi
exit "$FAIL"
