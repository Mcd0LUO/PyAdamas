#!/usr/bin/env bash
# tools/incbuild.sh —— 自举增量构建验证（check）与数据表（bench）。R28。
#
# pa 是「编译单元 = 模块」的静态语言：每个模块产物（mod.s/mod.o/mod.pya +
# manifest）缓存在 PYADAMAS_CACHE_DIR 下，目录键 = 模块名 + 模块版本 + 源码
# 内容哈希 [+ 工具链指纹（R28）]。本脚本守/量两件事：
#
#   check  增量语义：改一行只重编 1 个模块；改接口只失效该模块 + 直接导入方；
#          缓存命中 vs 全量重编的 mod.s/mod.pya/可执行文件逐字节一致；换编译器
#          后产物按工具链分桶共存、切回直接命中（PYADAMAS_INC_TOOLCHAIN=0 回退）；
#          PYADAMAS_CC_FLAGS 进工具链指纹（不再误命中别的 cc flags 的 mod.o）。
#   bench  N 模块链程序的「冷/热/改叶子/改中间/改入口/改接口/全量」墙钟中位数
#          与重编模块数（load= 为 PYADAMAS_TIMING 打印的加载阶段耗时）。
#
# 用法：
#   bash tools/incbuild.sh check [--pyadamas PATH] [--modules N] [--funcs F]
#   bash tools/incbuild.sh bench [--pyadamas PATH] [--modules N] [--funcs F] [--iters K]
#
# 默认编译器 $PYADAMAS 或 build/lead/pyadamas；语料在 mktemp 目录现场生成并清理。
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PY="${PYADAMAS:-$ROOT/build/lead/pyadamas}"
MODE=${1:-check}
shift || true
MODULES=20
FUNCS=16
ITERS=5
while [ $# -gt 0 ]; do
  case "$1" in
    --pyadamas) PY=$2; shift 2 ;;
    --modules) MODULES=$2; shift 2 ;;
    --funcs) FUNCS=$2; shift 2 ;;
    --iters) ITERS=$2; shift 2 ;;
    -h|--help) sed -n "2,22p" "$0"; exit 0 ;;
    *) echo "incbuild: unknown arg $1" >&2; exit 2 ;;
  esac
done
[ -x "$PY" ] || { echo "incbuild: no pyadamas at $PY" >&2; exit 2; }
case "$MODE" in check|bench) ;; *) echo "incbuild: mode must be check|bench" >&2; exit 2 ;; esac

WORK=$(mktemp -d "${TMPDIR:-/tmp}/incbuild.XXXXXX") || exit 2
trap 'rm -rf "$WORK"' EXIT
PROJ="$WORK/proj"; CACHE="$WORK/cache"; OUT="$WORK/p"; LAST_ERR="$WORK/last.err"
UNITS=$((MODULES + 1))

# ── 语料：m0 无依赖；mi 导入 m(i-1)（纯链 -> 接口失效只到直接导入方）。
gen_corpus() {
  mkdir -p "$PROJ"
  local i j f
  i=0
  while [ "$i" -lt "$MODULES" ]; do
    f="$PROJ/m$i.py"
    {
      [ "$i" -gt 0 ] && echo "import m$((i-1))"
      j=0
      while [ "$j" -lt "$FUNCS" ]; do
        if [ "$i" -eq 0 ]; then
          printf "def f%d(x: int) -> int:\n    s: int = x + %d\n    for k in range(6):\n        s = s * 3 + k * %d - (s // 7)\n    return s\n\n" "$j" "$j" "$((j+1))"
        else
          printf "def f%d(x: int) -> int:\n    y: int = m%d.f%d(x)\n    s: int = y + %d\n    for k in range(6):\n        s = s * 3 + k - (s // 7)\n    return s\n\n" "$j" "$((i-1))" "$j" "$((j+1))"
        fi
        j=$((j+1))
      done
    } > "$f"
    i=$((i+1))
  done
  {
    echo "import m$((MODULES-1))"
    echo "t: int = 1"
    j=0
    while [ "$j" -lt "$FUNCS" ]; do echo "print(m$((MODULES-1)).f$j(t))"; j=$((j+1)); done
  } > "$PROJ/main.py"
}

# ── 构建与统计
build() { # build <out> [extra args...]
  local out=$1; shift
  PYADAMAS_CACHE_DIR="$CACHE" "$PY" build -v "$@" -o "$out" "$PROJ/main.py" 2>"$LAST_ERR"
}
build_count()  { grep -c "building module" "$LAST_ERR" 2>/dev/null || true; }
cached_count() { grep -c "cached module" "$LAST_ERR" 2>/dev/null || true; }
built_names()  { sed -n "s/^note: building module //p" "$LAST_ERR" | sort | tr "\n" " "; }
load_ms()      { sed -n "s/^\[timing\] load=\([0-9.]*\) ms.*/\1/p" "$LAST_ERR" | head -1; }
reset_cache()  { rm -rf "$CACHE"; }
impl_edit()    { echo "# rev $(date +%s%N)" >> "$PROJ/m$1.py"; }
iface_edit()   { printf "\ndef extra_%s(x: int) -> int:\n    return x + 1\n" "$(date +%s%N)" >> "$PROJ/m$1.py"; }
entry_edit()   { echo "# rev $(date +%s%N)" >> "$PROJ/main.py"; }

gen_corpus

# ════════════════════════════════════════════════════════════════════════
if [ "$MODE" = "check" ]; then
  FAIL=0
  ok()  { printf "  %-58s ok\n" "$1"; }
  bad() { printf "  %-58s FAIL: %s\n" "$1" "$2"; FAIL=1; }
  echo "incbuild check: $UNITS 单元（$MODULES 模块 + 入口），编译器 $PY"

  # 1) 冷构建 / 热命中
  reset_cache
  build "$OUT" || { bad "cold build" "exit"; exit 1; }
  [ "$(build_count)" = "$UNITS" ] && ok "冷构建：全部 $UNITS 单元重编" || bad "冷构建" "$(build_count)"
  build "$OUT" || bad "hot build" "exit"
  [ "$(build_count)" = 0 ] && [ "$(cached_count)" = "$UNITS" ] && ok "热构建：0 重编 / $UNITS 命中" || bad "热构建" "built=$(build_count) cached=$(cached_count)"

  # 2) 改一行实现（接口不变）：只重编该模块
  MID=$((MODULES / 2))
  impl_edit "$MID"
  build "$OUT" || bad "impl edit build" "exit"
  [ "$(build_count)" = 1 ] && [ "$(built_names)" = "m$MID " ] && ok "改一行实现（m$MID）：只重编 1 模块，链下游全部命中" || bad "改一行实现" "built=$(build_count) [$(built_names)]"
  sed -i "s/s = s \* 3 + k \* 1 - (s \/\/ 7)/s = s * 3 + k * 1 - (s \/\/ 7) + 0/" "$PROJ/m0.py"
  build "$OUT" || bad "real body edit build" "exit"
  [ "$(build_count)" = 1 ] && [ "$(built_names)" = "m0 " ] && ok "改 m0 真实代码（非注释）：只重编 m0（接口稳定）" || bad "改真实代码" "built=$(build_count) [$(built_names)]"

  # 3) 改接口：只失效「该模块 + 直接导入方」
  iface_edit 0
  build "$OUT" || bad "iface edit leaf build" "exit"
  [ "$(build_count)" = 2 ] && [ "$(built_names)" = "m0 m1 " ] && ok "改 m0 接口：重编 m0+m1，m2.. 命中" || bad "改 m0 接口" "built=$(build_count) [$(built_names)]"
  iface_edit "$MID"
  build "$OUT" || bad "iface edit mid build" "exit"
  [ "$(build_count)" = 2 ] && [ "$(built_names)" = "m$MID m$((MID+1)) " ] && ok "改 m$MID 接口：重编该模块 + 直接导入方" || bad "改中间接口" "built=$(build_count) [$(built_names)]"

  # 4) 改入口：只重编入口
  entry_edit
  build "$OUT" || bad "entry edit build" "exit"
  [ "$(build_count)" = 1 ] && [ "$(built_names)" = "__entry__ " ] && ok "改入口：只重编 __entry__" || bad "改入口" "built=$(build_count) [$(built_names)]"

  # 5) 缓存命中 vs 全量重编：产物逐字节一致
  build "$OUT" || bad "det build hit" "exit"
  cp "$OUT" "$WORK/p_hit"
  find "$CACHE" -name mod.s   -exec md5sum {} + 2>/dev/null | sed "s#$CACHE##" | sort > "$WORK/s_hit"
  find "$CACHE" -name mod.pya -exec md5sum {} + 2>/dev/null | sed "s#$CACHE##" | sort > "$WORK/pya_hit"
  build "$OUT" --rebuild || bad "det build miss" "exit"
  cp "$OUT" "$WORK/p_miss"
  find "$CACHE" -name mod.s   -exec md5sum {} + 2>/dev/null | sed "s#$CACHE##" | sort > "$WORK/s_miss"
  find "$CACHE" -name mod.pya -exec md5sum {} + 2>/dev/null | sed "s#$CACHE##" | sort > "$WORK/pya_miss"
  cmp -s "$WORK/s_hit" "$WORK/s_miss" && ok "确定性：命中 vs 重编的 mod.s 逐字节一致" || bad "确定性 mod.s" "diff"
  cmp -s "$WORK/pya_hit" "$WORK/pya_miss" && ok "确定性：接口 mod.pya 逐字节一致" || bad "确定性 mod.pya" "diff"
  cmp -s "$WORK/p_hit" "$WORK/p_miss" && ok "确定性：可执行文件逐字节一致" || bad "确定性 exe" "diff"
  "$WORK/p_hit" > "$WORK/out_hit" 2>&1; "$WORK/p_miss" > "$WORK/out_miss" 2>&1
  cmp -s "$WORK/out_hit" "$WORK/out_miss" && ok "确定性：程序输出一致" || bad "确定性 output" "diff"

  # 6) 工具链分桶：换编译器全量重编；切回直接命中；=0 回退旧键
  reset_cache
  PYADAMAS_TOOLCHAIN_ID=A build "$OUT"; [ "$(build_count)" = "$UNITS" ] && ok "工具链 A：冷构建 $UNITS 单元" || bad "工具链 A 冷" "$(build_count)"
  PYADAMAS_TOOLCHAIN_ID=A build "$OUT"; [ "$(build_count)" = 0 ] && ok "工具链 A：热命中" || bad "工具链 A 热" "$(build_count)"
  PYADAMAS_TOOLCHAIN_ID=B build "$OUT"; [ "$(build_count)" = "$UNITS" ] && ok "工具链 A→B：全量重编（编译器变了）" || bad "工具链 A→B" "$(build_count)"
  PYADAMAS_TOOLCHAIN_ID=B build "$OUT"; [ "$(build_count)" = 0 ] && ok "工具链 B：热命中" || bad "工具链 B 热" "$(build_count)"
  PYADAMAS_TOOLCHAIN_ID=A build "$OUT"; [ "$(build_count)" = 0 ] && ok "工具链 B→A：切回直接命中（按工具链分桶共存）" || bad "工具链 B→A" "$(build_count)"
  PYADAMAS_INC_TOOLCHAIN=0 PYADAMAS_TOOLCHAIN_ID=B build "$OUT"
  PYADAMAS_INC_TOOLCHAIN=0 PYADAMAS_TOOLCHAIN_ID=A build "$OUT"
  [ "$(build_count)" = "$UNITS" ] && ok "PYADAMAS_INC_TOOLCHAIN=0：回退旧键（切回 A 全量重编）" || bad "工具链回退" "$(build_count)"

  # 7) cc flags 进工具链指纹（R28 修的缺口）
  reset_cache
  build "$OUT"; [ "$(build_count)" = "$UNITS" ] && ok "cc flags：默认构建冷" || bad "cc flags 默认" "$(build_count)"
  PYADAMAS_CC_FLAGS=-g build "$OUT"; [ "$(build_count)" = "$UNITS" ] && ok "PYADAMAS_CC_FLAGS=-g：全量重编（不误命中普通 mod.o）" || bad "cc flags -g" "$(build_count)"
  PYADAMAS_CC_FLAGS=-g build "$OUT"; [ "$(build_count)" = 0 ] && ok "PYADAMAS_CC_FLAGS=-g：热命中" || bad "cc flags -g 热" "$(build_count)"
  build "$OUT"; [ "$(build_count)" = 0 ] && ok "切回默认 cc flags：命中自己的桶" || bad "cc flags 切回" "$(build_count)"

  [ "$FAIL" = 0 ] && echo "incbuild check: PASS" || echo "incbuild check: FAIL"
  exit "$FAIL"
fi

# ════════════════════════════════════════════════════════════════════════
# bench
T_MS=0
timed_build() { # timed_build [extra args...]
  local t0 t1 rc
  t0=$(date +%s%N)
  PYADAMAS_CACHE_DIR="$CACHE" PYADAMAS_TIMING=1 "$PY" build -v "$@" -o "$OUT" "$PROJ/main.py" 2>"$LAST_ERR" >/dev/null
  rc=$?
  t1=$(date +%s%N)
  T_MS=$(( (t1 - t0) / 1000000 ))
  return $rc
}
med() { echo $* | tr " " "\n" | sort -n | awk '{a[NR]=$1} END {print a[int((NR+1)/2)]}'; }
row() { # row <label> <ms-list> <built> <cached> <load-list>
  printf "  %-28s %8s ms   built=%-3s cached=%-3s load=%s\n" \
    "$1" "$(med $2)" "$3" "$4" "$(med ${5:-0})"
}

echo "incbuild bench: $UNITS 单元（$MODULES 模块 x $FUNCS 函数 + 入口），iters=$ITERS"
echo "  编译器：$PY   PYADAMAS_CACHE_DIR=<tmp>"
echo

# 冷构建：每次清空缓存 -> 全量编译；3 次取中位
TIMES=""; LOADS=""
i=1
while [ "$i" -le 3 ]; do
  reset_cache
  timed_build || { echo "cold build failed" >&2; exit 1; }
  TIMES="$TIMES $T_MS"; LOADS="$LOADS $(load_ms)"
  i=$((i+1))
done
row "冷构建（空缓存）" "$TIMES" "$UNITS" 0 "$LOADS"

# 热构建
TIMES=""; LOADS=""
i=1
while [ "$i" -le "$ITERS" ]; do
  timed_build || { echo "hot build failed" >&2; exit 1; }
  TIMES="$TIMES $T_MS"; LOADS="$LOADS $(load_ms)"
  i=$((i+1))
done
row "热构建（无改动）" "$TIMES" 0 "$UNITS" "$LOADS"

# 编辑场景：每次迭代先做一次唯一的编辑，再计时（每轮都是「真实增量」）
bench_edits() { # bench_edits <label> <built> <cached> <edit-fn> <edit-arg>
  local times="" loads="" i
  i=1
  while [ "$i" -le "$ITERS" ]; do
    "$4" "$5"
    timed_build || { echo "bench build failed: $1" >&2; exit 1; }
    times="$times $T_MS"; loads="$loads $(load_ms)"
    i=$((i+1))
  done
  row "$1" "$times" "$2" "$3" "$loads"
}
MID=$((MODULES / 2))
bench_edits "改 m0 实现（叶子）"        1 "$((UNITS-1))" impl_edit 0
bench_edits "改 m$MID 实现（中间）"     1 "$((UNITS-1))" impl_edit "$MID"
bench_edits "改入口"                    1 "$((UNITS-1))" entry_edit ""
bench_edits "改 m0 接口（叶子）"        2 "$((UNITS-2))" iface_edit 0
bench_edits "改 m$MID 接口（中间）"     2 "$((UNITS-2))" iface_edit "$MID"

# 全量 --rebuild（不走缓存，每次全部重编）
TIMES=""; LOADS=""
i=1
while [ "$i" -le 3 ]; do
  timed_build --rebuild || { echo "full build failed" >&2; exit 1; }
  TIMES="$TIMES $T_MS"; LOADS="$LOADS $(load_ms)"
  i=$((i+1))
done
row "全量 --rebuild" "$TIMES" "$UNITS" 0 "$LOADS"

echo
echo "注：load= 为 PYADAMAS_TIMING 打印的加载/解析阶段耗时（R28 加的诊断；旧编译器不打印）。"
echo "    增量墙钟 = 进程启动 + load（全部模块的文件读取/哈希/解析/import 图）+ 命中模块"
echo "    的 manifest/接口校验 + 重编模块的 check/lower/codegen/as + 链接。"
