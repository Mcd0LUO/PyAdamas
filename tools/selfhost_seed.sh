#!/usr/bin/env bash
# tools/selfhost_seed.sh —— 自举 seed（stage1）生成与固定点 sha 校验（R71 切换计划）
#
# 口径/背景：docs/arch/162-r71-selfhost-switch-plan.md。
# 本脚本只读 stage0（C++ 编译器）与 selfhost/，只写 --out（默认 build/seed/）；
# 不构建 stage0、不改 src/runtime/selfhost。
#
# 链路：
#   stage0 = C++ 编译器（种子）
#   seed   = stage0 -O2 编译 L5 全量拼合源码 → 自举编译器二进制（= bfp2 的 stage1）
#   P1     = seed canonical 发射 L5；stage2 = as+cc(P1 + rt.o)
#   P2     = stage2 canonical 发射 L5；stage3 = as+cc(P2 + rt.o)
#   --verify 判据：P1 == P2（asm 逐字节）+ stage2 == stage3（二进制逐字节），
#   与 tools/bootstrap_fixedpoint2.sh 的主/次判据同口径。
#
# 产物布局（build/seed/，已被 .gitignore 的 build/ 覆盖；L5 绝对路径进产物，
# 跨机器复现须保持同路径）：
#   L5_full.py / seed / rt.o（+ rt_asan.o，若 stage0 同目录存在）/ manifest.json
#   --verify 追加：P1.s / P2.s / stage2 / stage3
#
# R72 CLI（docs/arch/164-r72-selfhost-cli.md）：seed 同时是用户前端（build/run/asm/
# check/deps/--help）；rt.o 放在 seed 同目录后 `seed build/run` 默认可定位运行时。
#
# 用法：bash tools/selfhost_seed.sh [--dry-run|--verify] [选项]
#   --stage0 PATH       C++ 编译器（默认 PYADAMAS_STAGE0 → build/lead/pyadamas → 主树同路径）
#   --rt-o PATH         stage0 runtime 目标（默认 stage0 同目录 rt.o）
#   --out DIR           产物目录（默认 <repo>/build/seed）
#   --o-level LVL       seed 构建档位（默认 -O2 生产形态）
#   --work DIR          临时工作目录（默认 <out>/work）
#   --json PATH         manifest 路径（默认 <out>/manifest.json）
#   --verify            跑 P1==P2 + stage2==stage3 固定点校验
#   --no-rebuild        复用已有 L5_full.py/seed（只跑 --verify 或仅登记）
#   --skip-split-check  跳过 selfhost 拆分完整性前置检查
#   --keep-work         保留临时工作目录
#   --dry-run           只打印计划命令/路径，不写盘
#   -h, --help          帮助
# 退出码：0 成功/固定点成立；1 校验失败；2 环境/参数/构建错误。
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
STAGE0=${PYADAMAS_STAGE0:-}
RT_O=${BOOTSTRAP_RT_O:-}
OUT="$ROOT/build/seed"
WORK=""
OLEVEL=-O2
VERIFY=0
NO_REBUILD=0
SKIP_SPLIT=0
KEEP_WORK=0
DRY_RUN=0
JSON=""

die() { echo "selfhost_seed: $*" >&2; exit 2; }
failrun() { echo "selfhost_seed: $*" >&2; exit 1; }
say() { echo "$*"; }
sha() { sha256sum "$1" | cut -d" " -f1; }
short() { cut -c1-16; }
nowms() { date +%s%3N; }
firstline() { head -1 "$1" 2>/dev/null | cut -c1-220; }

usage() {
cat <<'USAGE'
tools/selfhost_seed.sh —— 自举 seed（stage1）生成与固定点 sha 校验

用法: bash tools/selfhost_seed.sh [--dry-run|--verify] [选项]
  --stage0 PATH       C++ 编译器（默认 build/lead/pyadamas）
  --rt-o PATH         stage0 runtime 目标（默认 stage0 同目录 rt.o）
  --out DIR           产物目录（默认 build/seed）
  --o-level LVL       构建档位（默认 -O2）
  --work DIR          临时工作目录（默认 <out>/work）
  --json PATH         manifest 路径（默认 <out>/manifest.json）
  --verify            P1==P2 + stage2==stage3 固定点校验
  --no-rebuild        复用已有 L5/seed
  --skip-split-check  跳过 selfhost 拆分完整性检查
  --keep-work         保留临时工作目录
  --dry-run           只打印计划，不写盘
  -h, --help          帮助

产物：build/seed/{L5_full.py,seed,manifest.json}；--verify 另加 P1.s/P2.s/stage2/stage3。
判据：seed = stage0 -O2 编 L5；P1==P2（asm）且 stage2==stage3（二进制）。
USAGE
}

while [ $# -gt 0 ]; do
  case "$1" in
    --stage0) [ $# -ge 2 ] || die "missing value: --stage0"; STAGE0=$2; shift 2 ;;
    --rt-o) [ $# -ge 2 ] || die "missing value: --rt-o"; RT_O=$2; shift 2 ;;
    --out) [ $# -ge 2 ] || die "missing value: --out"; OUT=$2; shift 2 ;;
    --work) [ $# -ge 2 ] || die "missing value: --work"; WORK=$2; shift 2 ;;
    --o-level) [ $# -ge 2 ] || die "missing value: --o-level"; OLEVEL=$2; shift 2 ;;
    --json) [ $# -ge 2 ] || die "missing value: --json"; JSON=$2; shift 2 ;;
    --verify) VERIFY=1; shift ;;
    --no-rebuild) NO_REBUILD=1; shift ;;
    --skip-split-check) SKIP_SPLIT=1; shift ;;
    --keep-work) KEEP_WORK=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option: $1（--help 看用法）" ;;
  esac
done

# 环境净化：清空继承的 PYADAMAS_*（会改 codegen/缓存键；确定性契约）。
UNSET_ARGS=""
for kv in $(env); do
  case "$kv" in
    PYADAMAS_*=*) v=${kv%%=*}; UNSET_ARGS="$UNSET_ARGS -u $v"; unset "$v" ;;
  esac
done

# stage0 定位（worktree 优先 build/lead，回退主树 build/lead）。
if [ -z "$STAGE0" ]; then
  GIT_COMMON=$(git -C "$ROOT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
  if [ -x "$ROOT/build/lead/pyadamas" ]; then
    STAGE0="$ROOT/build/lead/pyadamas"
  elif [ -n "$GIT_COMMON" ] && [ -x "$(cd "$GIT_COMMON/.." && pwd)/build/lead/pyadamas" ]; then
    STAGE0="$(cd "$GIT_COMMON/.." && pwd)/build/lead/pyadamas"
  fi
fi
if [ -z "$RT_O" ] && [ -n "$STAGE0" ]; then RT_O="$(dirname "$STAGE0")/rt.o"; fi

# --out 规范成绝对路径（L5 绝对路径进产物；固定路径才能跨运行复现）。
case "$OUT" in /*) ;; *) OUT="$ROOT/$OUT" ;; esac
if [ -n "$WORK" ]; then
  case "$WORK" in /*) ;; *) WORK="$ROOT/$WORK" ;; esac
else
  WORK="$OUT/work"
fi
[ -n "$JSON" ] || JSON="$OUT/manifest.json"
SELFHOST_SPLICE="$ROOT/tools/selfhost_splice.py"
SPLIT_CHECK="$ROOT/tools/selfhost_split_check.py"
SEED="$OUT/seed"
L5="$OUT/L5_full.py"
CACHE0="$OUT/cache/stage0"
SMOKE="$ROOT/tests/selfhost/e2e_cases/rec_fact.py"

dry_run() {
  say "selfhost_seed dry-run（不写盘、不构建）"
  say "  repo     : $ROOT"
  say "  stage0   : ${STAGE0:-<缺失>}"
  say "  rt.o     : ${RT_O:-<stage0 同目录>}"
  say "  out      : $OUT"
  say "  work     : $WORK"
  say "  json     : $JSON"
  say "  o-level  : $OLEVEL  verify=$VERIFY no_rebuild=$NO_REBUILD"
  say "  env 清理 :${UNSET_ARGS:- <none>}"
  say ""
  say "[1/5] python3 $SPLIT_CHECK --quiet"
  say "[2/5] python3 $SELFHOST_SPLICE gen --work $WORK/l5gen && cp $WORK/l5gen/amal/L5_full.py $L5"
  say "[3/5] ( cd $ROOT && PYADAMAS_CACHE_DIR=$CACHE0 $STAGE0 build $OLEVEL -o $SEED $L5 )"
  say "      smoke: $SEED $SMOKE $WORK/smoke.s --mode=canonical"
  say "      cli  : $SEED --help；$SEED deps --json /dev/stdin <<< 'x = 1'"
  say "      rt.o : cp $RT_O $OUT/rt.o（自举 build/run 的默认运行时对象）"
  if [ "$VERIFY" = "1" ]; then
    say "[4/5] $SEED $L5 $OUT/P1.s --mode=canonical"
    say "      as --64 -o $WORK/gen/prog.o $OUT/P1.s && cc -O0 -o $OUT/stage2 $WORK/gen/prog.o $RT_O -lm -lpthread -ldl"
    say "[5/5] $OUT/stage2 $L5 $OUT/P2.s --mode=canonical；cmp P1 P2 + cmp stage2 stage3"
  else
    say "[4/5] --verify 未开：只生成 seed + manifest"
  fi
  say ""
  say "计划：phase=$([ "$VERIFY" = "1" ] && echo generate+verify || echo generate)"
}

if [ "$DRY_RUN" = "1" ]; then dry_run; exit 0; fi

# ---------- 前置检查 ----------
for tool in cc as python3 sha256sum cmp wc cut head env date; do
  command -v "$tool" > /dev/null 2>&1 || die "missing required tool: $tool"
done
[ -n "$STAGE0" ] || die "stage0 编译器未找到（--stage0 / PYADAMAS_STAGE0 / build/lead/pyadamas）"
[ -x "$STAGE0" ] || die "stage0 不可执行: $STAGE0"
case "$STAGE0" in /*) ;; *) STAGE0="$(cd "$(dirname "$STAGE0")" && pwd)/$(basename "$STAGE0")" ;; esac
[ -n "$RT_O" ] || die "rt.o 未找到（--rt-o / BOOTSTRAP_RT_O）"
[ -f "$RT_O" ] || die "stage0 runtime object not found: $RT_O"
[ -f "$SELFHOST_SPLICE" ] || die "缺少 tools/selfhost_splice.py"
[ -f "$SMOKE" ] || die "缺少冒烟用例: $SMOKE"
mkdir -p "$OUT" "$WORK" || die "cannot create out/work: $OUT"

# stage0 调用：固定 cd 到仓库根（stage0 有 cwd/stdlib 依赖）+ 净化环境 + 固定 cache。
stage0_run() { ( cd "$ROOT" && env $UNSET_ARGS PYADAMAS_CACHE_DIR="$CACHE0" "$STAGE0" "$@" ); }
seed_run() { ( cd "$ROOT" && env $UNSET_ARGS "$@" ); }
cleanup() {
  local rc=$?
  if [ "$KEEP_WORK" = "1" ]; then say "（保留 work 目录：$WORK）"; return 0; fi
  if [ "$rc" -ne 0 ]; then say "（失败：保留 work 目录便于诊断：$WORK）" >&2; return 0; fi
  rm -rf "$WORK"
  return 0
}
trap cleanup EXIT

T0=$(nowms)
say "selfhost_seed：seed 生成$([ "$VERIFY" = "1" ] && echo " + 固定点 sha 校验")"
say "  stage0=$STAGE0"
say "  rt.o=$RT_O"
say "  out=$OUT"
say "  work=$WORK"
say ""

# ==========================================================================
# [1/5] selfhost 拆分完整性（顺序契约 / 每段 <=1200 行 / 逆变换 sha）
# ==========================================================================
if [ "$SKIP_SPLIT" = "1" ]; then
  say "[1/5] split 完整性：SKIP（--skip-split-check）"
else
  say "[1/5] split 完整性：selfhost_split_check.py --quiet"
  T=$(nowms)
  python3 "$SPLIT_CHECK" --quiet > "$WORK/split.log" 2>&1 || { tail -20 "$WORK/split.log" >&2; failrun "selfhost 拆分完整性检查失败"; }
  say "      OK（$(( $(nowms) - T ))ms）"
fi
say ""

# ==========================================================================
# [2/5] L5 全量拼合（manifest 是拼接顺序唯一事实来源）
# ==========================================================================
L5_REUSED=0
if [ "$NO_REBUILD" = "1" ] && [ -s "$L5" ] && [ -x "$SEED" ]; then
  L5_REUSED=1
  say "[2/5] L5：复用 $L5（--no-rebuild）"
else
  say "[2/5] L5：selfhost_splice.py gen（整个自举编译器拼合件）"
  T=$(nowms)
  rm -rf "$WORK/l5gen"
  python3 "$SELFHOST_SPLICE" gen --work "$WORK/l5gen" > "$WORK/l5gen.log" 2>&1 || { tail -20 "$WORK/l5gen.log" >&2; failrun "L5 拼合失败（AST/token 校验未通过）"; }
  [ -s "$WORK/l5gen/amal/L5_full.py" ] || failrun "L5 拼合失败：未产出 L5_full.py"
  cp "$WORK/l5gen/amal/L5_full.py" "$L5" || failrun "cannot copy L5"
  say "      L5：$(wc -c < "$L5")B / $(wc -l < "$L5") 行（$(( $(nowms) - T ))ms）"
fi
L5_SHA=$(sha "$L5") || failrun "cannot hash L5"
L5_LINES=$(wc -l < "$L5")
[ "$L5_LINES" -gt 0 ] || failrun "L5 为空: $L5"
say "      L5 sha256=$(printf %s "$L5_SHA" | short)..."
say ""

# ==========================================================================
# [3/5] seed = stage0 OLEVEL 编 L5（清空缓存 = 冷构建可复现）
# ==========================================================================
if [ "$L5_REUSED" = "1" ]; then
  say "[3/5] seed：复用 $SEED（--no-rebuild）"
else
  say "[3/5] seed = stage0 $OLEVEL 编 L5（cold build；cache=$CACHE0）"
  rm -rf "$CACHE0" && mkdir -p "$CACHE0" || failrun "cannot reset stage0 cache"
  T=$(nowms)
  stage0_run build "$OLEVEL" -o "$SEED" "$L5" > "$WORK/seed_build.out" 2> "$WORK/seed_build.err" || { tail -20 "$WORK/seed_build.err" >&2; failrun "stage0 构建 seed 失败"; }
  SEED_MS=$(( $(nowms) - T ))
  [ -x "$SEED" ] || failrun "seed 未生成: $SEED"
  say "      seed：$(wc -c < "$SEED")B build=${SEED_MS}ms"
fi
[ "$(sha "$L5")" = "$L5_SHA" ] || failrun "L5 在构建期间变化：拒绝不确定输入"
SEED_BYTES=$(wc -c < "$SEED")
SEED_SHA=$(sha "$SEED")
seed_run "$SEED" "$SMOKE" "$WORK/smoke.s" --mode=canonical > "$WORK/smoke.out" 2> "$WORK/smoke.err" || { tail -5 "$WORK/smoke.err" >&2; failrun "seed 冒烟失败（canonical 发射 rec_fact）"; }
[ -s "$WORK/smoke.s" ] || failrun "seed 冒烟产物为空"
say "      smoke：canonical accepted（$(wc -l < "$WORK/smoke.s") 行 asm）"
# R72 CLI：seed 同目录放 rt.o（自举 build/run 默认查找）；rt_asan.o 存在时一并复制（--asan）。
cp "$RT_O" "$OUT/rt.o" || failrun "cannot copy rt.o next to seed"
ASAN_RT="$(dirname "$RT_O")/rt_asan.o"
if [ -f "$ASAN_RT" ]; then cp "$ASAN_RT" "$OUT/rt_asan.o" || failrun "cannot copy rt_asan.o next to seed"; fi
seed_run "$SEED" --help > "$WORK/cli_help.out" 2> "$WORK/cli_help.err" || failrun "seed --help 失败"
seed_run "$SEED" deps --json /dev/stdin <<< 'x = 1' > "$WORK/cli_deps.json" 2> "$WORK/cli_deps.err" || failrun "seed deps --json 失败"
CLI_VERSION=$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert isinstance(d.get("compiler"), dict); print(d["compiler"].get("version", ""))' "$WORK/cli_deps.json") || failrun "seed deps --json 不是合法 JSON"
say "      cli  ：--help ok；deps --json ok（version=$CLI_VERSION，rt.o 已复制）"
say "      seed sha256=$(printf %s "$SEED_SHA" | short)..."
say ""

# ==========================================================================
# [4/5][5/5] --verify：固定点 sha 校验（P1==P2、stage2==stage3）
# ==========================================================================
P1=""; P2=""; STAGE2=""; STAGE3=""
FIXPOINT=skip
if [ "$VERIFY" != "1" ]; then
  say "[4/5] --verify 未开：跳过 P1/P2 与 stage2/stage3（只生成 seed）"
else
  say "[4/5] P1 = seed canonical 发射 L5"
  P1="$OUT/P1.s"
  rm -f "$P1" "$P1.ir"
  T=$(nowms)
  seed_run "$SEED" "$L5" "$P1" --mode=canonical > "$WORK/p1.out" 2> "$WORK/p1.err" || { tail -10 "$WORK/p1.err" >&2; failrun "P1 发射失败（seed 自编译 rc!=0）"; }
  [ -s "$P1" ] || failrun "P1 为空"
  say "      P1：$(wc -l < "$P1") 行 / $(wc -c < "$P1")B（$(( $(nowms) - T ))ms）"
  say "[5/5] stage2 = as+cc(P1 + rt.o)；P2 = stage2 发射 L5；stage3 = as+cc(P2)"
  GEN="$WORK/gen"; mkdir -p "$GEN" || failrun "cannot create gen dir"
  assemble_and_link() {
    as --64 -o "$GEN/prog.o" "$1" 2> "$GEN/as.err" || return 1
    cc -O0 -o "$GEN/prog.bin" "$GEN/prog.o" "$RT_O" -lm -lpthread -ldl 2> "$GEN/cc.err" || return 1
    cp "$GEN/prog.bin" "$2" || return 1
  }
  STAGE2="$OUT/stage2"
  assemble_and_link "$P1" "$STAGE2" || { say "as: $(firstline "$GEN/as.err")" >&2; say "cc: $(firstline "$GEN/cc.err")" >&2; failrun "stage2 链接失败"; }
  STAGE2_SHA=$(sha "$STAGE2")
  say "      stage2：$(wc -c < "$STAGE2")B"
  P2="$OUT/P2.s"
  rm -f "$P2" "$P2.ir"
  T=$(nowms)
  seed_run "$STAGE2" "$L5" "$P2" --mode=canonical > "$WORK/p2.out" 2> "$WORK/p2.err" || { tail -10 "$WORK/p2.err" >&2; failrun "P2 发射失败（stage2 自编译 rc!=0）"; }
  [ -s "$P2" ] || failrun "P2 为空"
  STAGE3="$OUT/stage3"
  assemble_and_link "$P2" "$STAGE3" || failrun "stage3 链接失败"
  STAGE3_SHA=$(sha "$STAGE3")
  say "      P2：$(wc -l < "$P2") 行 / $(wc -c < "$P2")B（$(( $(nowms) - T ))ms）"
  P1_SHA=$(sha "$P1")
  P2_SHA=$(sha "$P2")
  P1P2=0; BINEQ=0
  [ "$P1_SHA" = "$P2_SHA" ] && P1P2=1
  [ "$STAGE2_SHA" = "$STAGE3_SHA" ] && BINEQ=1
  if [ "$P1P2" = "1" ]; then
    say "      P1 == P2：$(wc -l < "$P1") 行 asm 逐字节相同"
  else
    say "      P1 != P2（${P1_SHA:0:16} vs ${P2_SHA:0:16}）" >&2
    failrun "固定点校验失败：P1 != P2"
  fi
  if [ "$BINEQ" = "1" ]; then
    say "      stage2 == stage3：二进制逐字节相同"
  else
    say "      stage2 != stage3（链接链不确定：as/cc/ld 版本或中间路径）" >&2
    failrun "固定点校验失败：stage2 != stage3"
  fi
  FIXPOINT=pass
fi

# ==========================================================================
# manifest（sha/版本/命令；写入 <out>/manifest.json）
# ==========================================================================
STAGE0_SHA=$(sha "$STAGE0")
RT_O_SHA=$(sha "$RT_O")
STAGE0_VERSION=$( cd "$ROOT" && "$STAGE0" --help 2>&1 | head -1 )
GIT_HEAD=$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)
GIT_DIRTY=$(git -C "$ROOT" status --porcelain 2>/dev/null | wc -l)
TOTAL_MS=$(( $(nowms) - T0 ))

python3 - "$JSON" "$ROOT" "$OUT" "$STAGE0" "$RT_O" "$L5" "$SEED" "$OLEVEL" "$FIXPOINT" "$STAGE0_VERSION" "$GIT_HEAD" "$GIT_DIRTY" "$TOTAL_MS" "$VERIFY" "$P1" "$P2" "$STAGE2" "$STAGE3" <<'PY' || failrun "写 manifest 失败"
import hashlib, json, os, sys

jp, root, out, stage0, rt_o, l5, seed, olevel, fixpoint = sys.argv[1:10]
stage0ver, git_head, git_dirty, total_ms, verify, p1, p2, s2, s3 = sys.argv[10:19]


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def info(path):
    if not path or not os.path.exists(path):
        return None
    return {"path": path, "bytes": os.path.getsize(path), "sha256": sha(path)}


def lines(path):
    if not path or not os.path.exists(path):
        return None
    n = 0
    with open(path, "rb") as f:
        for _ in f:
            n += 1
    return n


stage0_rec = info(stage0)
stage0_rec["version"] = stage0ver
rt_rec = info(rt_o)
l5_rec = info(l5)
l5_rec["lines"] = lines(l5)
seed_rec = info(seed)
seed_rec["o_level"] = olevel
fp = {"state": fixpoint}
p1_rec = info(p1)
p2_rec = info(p2)
s2_rec = info(s2)
s3_rec = info(s3)
if p1_rec and p2_rec:
    fp["p1_p2_equal"] = p1_rec["sha256"] == p2_rec["sha256"]
if s2_rec and s3_rec:
    fp["stage2_stage3_equal"] = s2_rec["sha256"] == s3_rec["sha256"]
m = {
    "schema": "pyadamas-selfhost-seed/1",
    "tool": "tools/selfhost_seed.sh",
    "docs": "docs/arch/162-r71-selfhost-switch-plan.md",
    "repo_root": root,
    "out_dir": out,
    "stage0": stage0_rec,
    "rt_o": rt_rec,
    "l5": l5_rec,
    "seed": seed_rec,
    "p1": p1_rec,
    "p2": p2_rec,
    "stage2": s2_rec,
    "stage3": s3_rec,
    "fixedpoint": fp,
    "verify": verify == "1",
    "git": {"head": git_head, "dirty_files": int(git_dirty)},
    "host": {"platform": sys.platform, "machine": os.uname().machine, "nproc": os.cpu_count()},
    "timing": {"total_ms": int(total_ms)},
    "commands": {
        "l5": "python3 tools/selfhost_splice.py gen --work <work>/l5gen",
        "seed_build": "PYADAMAS_CACHE_DIR=<out>/cache/stage0 <stage0> build -O2 -o <out>/seed <out>/L5_full.py",
        "p1": "<out>/seed <out>/L5_full.py <out>/P1.s --mode=canonical",
        "stage2": "as --64 -o <work>/gen/prog.o <out>/P1.s && cc -O0 -o <out>/stage2 <work>/gen/prog.o <rt.o> -lm -lpthread -ldl",
        "p2": "<out>/stage2 <out>/L5_full.py <out>/P2.s --mode=canonical",
        "stage3": "as --64 -o <work>/gen/prog.o <out>/P2.s && cc -O0 -o <out>/stage3 <work>/gen/prog.o <rt.o> -lm -lpthread -ldl",
    },
}
tmp = jp + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(m, f, ensure_ascii=False, indent=1)
    f.write(chr(10))
os.replace(tmp, jp)
print("manifest: " + jp)
PY

say ""
say "RESULT: OK$([ "$VERIFY" = "1" ] && echo "（seed + 固定点 sha 校验：P1==P2、stage2==stage3）" || echo "（seed 已生成；--verify 可跑固定点校验）")"
say "  seed    : $SEED（${SEED_BYTES}B sha256=$(printf %s "$SEED_SHA" | short)...）"
say "  L5      : $L5（${L5_LINES} 行 sha256=$(printf %s "$L5_SHA" | short)...）"
say "  manifest: $JSON"
exit 0
