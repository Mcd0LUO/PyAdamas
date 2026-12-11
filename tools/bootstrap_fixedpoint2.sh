#!/usr/bin/env bash
# tools/bootstrap_fixedpoint2.sh —— R40 stage2 fixed-point harness（stage1 -> stage2 -> stage3）
#
# 口径：docs/self-hosting.md §6、docs/arch/75-r31-fixedpoint.md、docs/arch/94-r40-stage2-prep.md §4。
#
# 命名（与 R31 文档 §1 对齐）：
#   stage0 = C++ 编译器（唯一构建者；本脚本**不构建**它，只使用 --stage0 指定的既有二进制）
#   stage1 = stage0(pa 编译器源码)                [2/8]
#   P1     = stage1(pa 编译器源码)                —— 第一代自举产物（asm）
#   stage2 = as+cc(P1 + rt.o)                     [5/8] 第二代编译器
#   P2     = stage2(pa 编译器源码)                —— 第二代自举产物（asm）
#   stage3 = as+cc(P2 + rt.o)                     [7/8] 第三代编译器（只用于次口径对比）
#   fixed point 主口径：P1 与 P2 **逐字节相同**（同源码路径、同 mode、同编译输入）；
#   次口径：stage2 与 stage3 二进制逐字节相同（as+cc 固定中间路径，消除 cc 临时名随机性）。
#
# 与 tools/bootstrap_fixedpoint.sh（R31）的分工：
#   * bfp.sh   = stage0->stage1 验证 + stage2「能不能开始」探针 + 缺口普查；
#   * bfp2.sh  = stage2 可达之后的**定点验收**（两代产物对比 + 差异定位），
#                现在就可用「未就绪报告」（readiness）与 --selftest 机制自检。
#
# 设计约束（确定性契约，见 docs/arch/94-r40-stage2-prep.md §3）：
#   * 两代编译的**输入源码路径逐字节相同**（都编译 <work>/amalgam/pa_compiler_src.py）；
#     asm 内嵌源路径（__file__ / .Ldbfile / .file 1 / str hash），路径不同 = 产物必然不同；
#   * 启动前清空继承的 PYADAMAS_* 环境（它们会改 codegen/缓存键；实测 NO_RA=1 即改 asm）；
#   * 每代 stage0 构建用独立 --cache 根，避免跨代缓存命中掩盖不确定性；
#   * as+cc 用**固定的中间路径**（<work>/gen/prog.o），避免 gcc 驱动随机临时名进入 .symtab。
#
# 用法：bash tools/bootstrap_fixedpoint2.sh [选项]
#   --stage0 PATH        stage0 编译器（默认 build/lead/pyadamas；worktree 下回退主仓库同路径）
#   --rt-o PATH          stage0 runtime 目标文件（默认 stage0 同目录 rt.o）
#   --o-level LVL        stage1 构建档位（默认 -O2）
#   --mode MODE          pa_compiler 发射模式：canonical|native|auto（默认 canonical = L5 验收口径）
#   --amalgam PATH       直接用预拼接的编译器源码（L5 全量拼接产物；默认按 R39 显式文件列表本地拼接）
#   --extra-src PATH     追加一个编译器源文件（可重复；拼在 lower 段之后、pa_compiler 之前）
#   --smoke-case PATH    功能冒烟用例（默认 tests/selfhost/e2e_cases/rec_fact.py）
#   --corpus DIR         fixed-point 达成后的差分语料目录（可选，默认不跑）
#   --corpus-limit N     差分语料上限（默认 8）
#   --cc-flags FLAGS     as+cc 链接的额外 flags（默认 -O0）
#   --work DIR           工作目录（默认 mktemp -d；须不存在或为空）
#   --keep               保留工作目录（默认只留 JSON）
#   --json PATH          汇总 JSON（默认 ${TMPDIR:-/tmp}/bootstrap_fixedpoint2.json）
#   --selftest           只跑 harness 机制自检（不需要 L5；不产生 fixed-point 证据）
#   --expect-not-ready   未就绪（fail-closed 自洽）也返回 0（R40 当前预期状态；CI 用）
#   --require-fixedpoint 未就绪算失败（发布闸门用）
#   -h|--help            帮助
#
# 退出码：0 = fixed point 已验证；3 = 未就绪但状态自洽（fail-closed、无静默产物；
#          R40 预期；--expect-not-ready 映射为 0，--require-fixedpoint 映射为 1）；
#          1 = 失败（状态不自洽 / 构建失败 / P1!=P2 / 二进制不一致）；2 = 环境/参数错误。
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
TAB='	'

STAGE0=${BOOTSTRAP_STAGE0:-}
RT_O=${BOOTSTRAP_RT_O:-}
OLEVEL=-O2
MODE=canonical
AMALGAM=
EXTRA_SRCS=()
SMOKE_CASE="$ROOT/tests/selfhost/e2e_cases/rec_fact.py"
CORPUS_DIR=
CORPUS_LIMIT=8
CC_FLAGS=-O0
WORK=
WORK_GIVEN=0
KEEP=0
JSON_PATH=
SELFTEST=0
EXPECT_NOT_READY=0
REQUIRE_FP=0
FAILS=0

die() { echo "bootstrap_fixedpoint2: $*" >&2; exit 2; }
failrun() { echo "bootstrap_fixedpoint2: $*" >&2; exit 1; }
say() { echo "$*"; }
now_ns() { date +%s%N; }
sha_of() { sha256sum "$1" | cut -d' ' -f1; }
first_line() { head -1 "$1" 2>/dev/null | cut -c1-220; }

usage() {
  echo "用法：bash tools/bootstrap_fixedpoint2.sh [--stage0 PATH] [--rt-o PATH] [--o-level LVL]"
  echo "        [--mode canonical|native|auto] [--amalgam PATH] [--extra-src PATH]... [--smoke-case PATH]"
  echo "        [--corpus DIR] [--corpus-limit N] [--cc-flags FLAGS]"
  echo "        [--work DIR] [--keep] [--json PATH] [--selftest] [--expect-not-ready] [--require-fixedpoint]"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --stage0) [ $# -ge 2 ] || die "missing value for --stage0"; STAGE0=$2; shift 2 ;;
    --rt-o) [ $# -ge 2 ] || die "missing value for --rt-o"; RT_O=$2; shift 2 ;;
    --o-level) [ $# -ge 2 ] || die "missing value for --o-level"; OLEVEL=$2; shift 2 ;;
    --mode) [ $# -ge 2 ] || die "missing value for --mode"; MODE=$2; shift 2 ;;
    --amalgam) [ $# -ge 2 ] || die "missing value for --amalgam"; AMALGAM=$2; shift 2 ;;
    --extra-src) [ $# -ge 2 ] || die "missing value for --extra-src"; EXTRA_SRCS+=("$2"); shift 2 ;;
    --smoke-case) [ $# -ge 2 ] || die "missing value for --smoke-case"; SMOKE_CASE=$2; shift 2 ;;
    --corpus) [ $# -ge 2 ] || die "missing value for --corpus"; CORPUS_DIR=$2; shift 2 ;;
    --corpus-limit) [ $# -ge 2 ] || die "missing value for --corpus-limit"; CORPUS_LIMIT=$2; shift 2 ;;
    --cc-flags) [ $# -ge 2 ] || die "missing value for --cc-flags"; CC_FLAGS=$2; shift 2 ;;
    --work) [ $# -ge 2 ] || die "missing value for --work"; WORK=$2; WORK_GIVEN=1; shift 2 ;;
    --keep) KEEP=1; shift ;;
    --json) [ $# -ge 2 ] || die "missing value for --json"; JSON_PATH=$2; shift 2 ;;
    --selftest) SELFTEST=1; shift ;;
    --expect-not-ready) EXPECT_NOT_READY=1; shift ;;
    --require-fixedpoint) REQUIRE_FP=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

case "$MODE" in
  canonical|native|auto) ;;
  *) die "--mode must be canonical|native|auto: $MODE" ;;
esac
case "$CORPUS_LIMIT" in
  ''|*[!0-9]*) die "--corpus-limit must be a non-negative integer: $CORPUS_LIMIT" ;;
esac

# ---------- 环境净化（确定性契约 §3）：清空继承的 PYADAMAS_* ----------
# 这些开关会改 codegen/缓存键（实测 PYADAMAS_NO_RA=1 即改 asm 28 行）。
# 本脚本需要设置的开关全部在**单条命令**里显式前缀（如 PYADAMAS_CACHE_DIR=...），
# 不污染全局；记录被清掉的变量名进 meta，便于复现/追责。
ENV_UNSET=""
for v in $(compgen -e); do
  case "$v" in
    PYADAMAS_*) ENV_UNSET="$ENV_UNSET $v"; unset "$v" ;;
  esac
done
export LC_ALL=C
export TZ=UTC

# ---------- 前置检查 ----------
for tool in cc as python3 sha256sum diff cmp wc cut head grep; do
  command -v "$tool" > /dev/null 2>&1 || die "missing required tool: $tool"
done
[ -f "$SMOKE_CASE" ] || die "smoke case not found: $SMOKE_CASE"

if [ -z "$STAGE0" ]; then
  GIT_COMMON=$(git -C "$ROOT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
  cand="$ROOT/build/lead/pyadamas"
  if [ -x "$cand" ]; then STAGE0=$cand; fi
  if [ -z "$STAGE0" ] && [ -n "$GIT_COMMON" ]; then
    main_root=$(cd "$GIT_COMMON/.." && pwd)
    cand="$main_root/build/lead/pyadamas"
    if [ -x "$cand" ]; then STAGE0=$cand; fi
  fi
  [ -n "$STAGE0" ] || STAGE0="$ROOT/build/lead/pyadamas"
fi
[ -x "$STAGE0" ] || die "stage0 not executable: $STAGE0（stage0 是 C++ 构建产物，本脚本不构建它）"
if [ -z "$RT_O" ]; then RT_O=$(dirname "$STAGE0")/rt.o; fi
[ -f "$RT_O" ] || die "stage0 runtime object not found: $RT_O（用 --rt-o 指定）"

# ---------- 工作目录 ----------
if [ "$WORK_GIVEN" = "0" ]; then
  WORK=$(mktemp -d "${TMPDIR:-/tmp}/bootstrap-fp2.XXXXXX") || die "mktemp failed"
  if [ "$KEEP" = "0" ]; then trap 'rm -rf "$WORK"' EXIT; fi
else
  if [ -e "$WORK" ]; then
    [ -d "$WORK" ] || die "work path is not a directory: $WORK"
    [ -z "$(ls -A "$WORK")" ] || die "work dir is not empty: $WORK"
  else
    mkdir -p "$WORK" || die "cannot create work dir: $WORK"
  fi
fi
if [ -z "$JSON_PATH" ]; then JSON_PATH=${TMPDIR:-/tmp}/bootstrap_fixedpoint2.json; fi
RESULTS=$WORK/results
GEN=$WORK/gen
AMALG_DIR=$WORK/amalgam
BIN_DIR=$WORK/bin
mkdir -p "$RESULTS" "$GEN" "$AMALG_DIR" "$BIN_DIR" "$WORK/cache" || die "cannot create work subdirs: $WORK"
SRC=$AMALG_DIR/pa_compiler_src.py
CACHE0=$WORK/cache/stage0
KV=$RESULTS/kv.tsv
: > "$KV"

meta() { printf '%s%s%s\n' "$1" "$TAB" "$2" >> "$KV"; }

STARTED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
meta started_at "$STARTED_AT"
meta tool tools/bootstrap_fixedpoint2.sh
meta docs docs/arch/94-r40-stage2-prep.md
meta kind "$([ "$SELFTEST" = "1" ] && echo selftest || echo stage2-fixedpoint)"
meta stage0_path "$STAGE0"
meta stage0_sha256 "$(sha_of "$STAGE0")"
meta stage0_version "$("$STAGE0" --help 2>&1 | head -1)"
meta rt_o_path "$RT_O"
meta rt_o_sha256 "$(sha_of "$RT_O")"
meta o_level "$OLEVEL"
meta mode "$MODE"
meta cc_flags "$CC_FLAGS"
meta host_arch "$(uname -srm)"
meta nproc "$(nproc 2>/dev/null || echo unknown)"
meta cc_version "$(cc --version 2>/dev/null | head -1)"
meta as_version "$(as --version 2>/dev/null | head -1)"
meta git_head "$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo unknown)"
meta git_dirty_files "$(git -C "$ROOT" status --porcelain 2>/dev/null | wc -l)"
meta work_dir "$WORK"
meta json_path "$JSON_PATH"
meta env_unset "$(echo "$ENV_UNSET" | cut -c2-)"
meta smoke_case "$SMOKE_CASE"
meta selftest "$SELFTEST"

say "bootstrap fixed-point 2 (stage1 -> stage2 -> stage3)"
say "  stage0 : $STAGE0"
say "  rt.o   : $RT_O"
say "  mode   : $MODE   o-level(build stage1): $OLEVEL"
say "  work   : $WORK"
if [ -n "$ENV_UNSET" ]; then say "  env    : 清空继承的 PYADAMAS_* 变量:$ENV_UNSET"; fi
say ""

# ---------- 共用小工具 ----------
# 固定路径 as+cc：同一套中间路径在 stage2/stage3 间复用，使二进制可比。
# 注意：不能直接 cc 编译 .s —— gcc 驱动会生成随机临时 .o 名，ld 把它写进 .symtab（实测），
# 导致同一份 .s 两次链接出的二进制不同；先用 as -o 固定路径再 cc 链接即可消除。
ASSEMBLE_ERR=0
LINK_ERR=0
assemble_and_link() {
  local in=$1 out=$2
  ASSEMBLE_ERR=0; LINK_ERR=0
  if ! as --64 -o "$GEN/prog.o" "$in" 2> "$GEN/as.err"; then ASSEMBLE_ERR=1; return 1; fi
  if ! cc $CC_FLAGS -o "$GEN/prog.bin" "$GEN/prog.o" "$RT_O" -lm -lpthread -ldl 2> "$GEN/cc.err"; then LINK_ERR=1; return 1; fi
  cp "$GEN/prog.bin" "$out" || return 1
  return 0
}

# 状态机：接受两种自洽状态——(rc=0 且产出非空 asm) 或 (rc=2 且 0 字节产物 = fail-closed)。
# 其它（崩溃 / rc=2 却写了半成品 / rc=0 空文件）一律“不自洽”。
classify_state() { # rc asm_path -> accepted|blocked|broken
  local rc=$1 f=$2 bytes=0 state=broken
  [ -f "$f" ] && bytes=$(wc -c < "$f")
  if [ "$rc" = "0" ] && [ "$bytes" -gt 0 ]; then state=accepted
  elif [ "$rc" = "2" ] && [ "$bytes" = "0" ]; then state=blocked
  fi
  echo "$state"
}

# 差异定位（asm 级）：首差行 / 所在 section 与函数 / diff 行数 / 是否仅路径相关。
locate_diff() { # a b out.json
  python3 - "$1" "$2" "$3" "$SRC" <<'PY'
import json
import sys
a_path, b_path, out_path, src = sys.argv[1:5]
def read_lines(p):
    with open(p, encoding='utf-8', errors='replace') as f:
        return f.read().split(chr(10))
A = read_lines(a_path)
B = read_lines(b_path)
n = min(len(A), len(B))
first = -1
diffs = []
for i in range(n):
    if A[i] != B[i]:
        if first < 0:
            first = i
        diffs.append(i)
if first < 0 and len(A) != len(B):
    first = n
def context(lines, idx):
    section = ''
    func = ''
    for j in range(max(0, idx), -1, -1):
        s = lines[j]
        if not func and s.startswith('# ---- '):
            func = s[7:].split(' (')[0]
        if not section and s.lstrip().startswith('.section '):
            section = s.strip()
        if func and section:
            break
    return section, func
hunks = 0
prev = -10
for i in diffs:
    if i - prev > 1:
        hunks += 1
    prev = i
pathish = 0
for i in diffs:
    lo = max(0, i - 4)
    hi = min(len(A), i + 5)
    window = A[lo:hi] + B[lo:hi]
    if any(src in x for x in window):
        pathish += 1
doc = {
    'a': a_path,
    'b': b_path,
    'a_lines': len(A),
    'b_lines': len(B),
    'first_diff_line': (first + 1) if first >= 0 else 0,
    'diff_lines': len(diffs) + (abs(len(A) - len(B)) if first >= 0 else 0),
    'hunks': hunks,
    'path_related_diff_lines': pathish,
    'path_only': bool(diffs) and pathish == len(diffs),
    'section': '',
    'function': '',
    'first_diff_a': '',
    'first_diff_b': '',
}
if first >= 0:
    doc['section'], doc['function'] = context(A, first)
    doc['first_diff_a'] = (A[first][:200] if first < len(A) else '<eof>')
    doc['first_diff_b'] = (B[first][:200] if first < len(B) else '<eof>')
with open(out_path, 'w', encoding='utf-8') as f:
    json.dump(doc, f, ensure_ascii=False, indent=1)
    f.write(chr(10))
if first >= 0:
    print('  first-diff: line %d section=%r func=%r' % (first + 1, doc['section'], doc['function']))
    print('    a: ' + doc['first_diff_a'])
    print('    b: ' + doc['first_diff_b'])
PY
}

json_summary() { # exit_code
  python3 - "$RESULTS" "$JSON_PATH" "$1" <<'PY'
import json
import os
import sys
res, out_path, exit_code = sys.argv[1], sys.argv[2], int(sys.argv[3])
def read_kv(p):
    d = {}
    if not os.path.exists(p):
        return d
    with open(p, encoding='utf-8') as f:
        for line in f:
            line = line.rstrip(chr(10))
            if not line:
                continue
            parts = line.split(chr(9), 1)
            d[parts[0]] = parts[1] if len(parts) > 1 else ''
    return d
def read_table(p):
    rows = []
    if not os.path.exists(p):
        return rows
    with open(p, encoding='utf-8') as f:
        lines = [x.rstrip(chr(10)) for x in f if x.strip()]
    if not lines:
        return rows
    hdr = lines[0].split(chr(9))
    for line in lines[1:]:
        parts = line.split(chr(9))
        if len(parts) < len(hdr):
            parts = parts + [''] * (len(hdr) - len(parts))
        rows.append(dict(zip(hdr, parts)))
    return rows
kv = read_kv(os.path.join(res, 'kv.tsv'))
doc = {}
bool_suffix = ('_ok', '_equal', '_deterministic', '_ready', '_verified', '_present', '_path_only')
for key, val in kv.items():
    node = doc
    parts = key.split('.')
    for p in parts[:-1]:
        node = node.setdefault(p, {})
    leaf = parts[-1]
    if val in ('0', '1') and leaf.endswith(bool_suffix):
        node[leaf] = val == '1'
    else:
        try:
            node[leaf] = int(val)
        except ValueError:
            node[leaf] = val
doc['exit_code'] = exit_code
for name, fn in (('probes', 'probes.tsv'), ('fixedpoint', 'fixedpoint.tsv'), ('corpus', 'corpus.tsv')):
    rows = read_table(os.path.join(res, fn))
    if rows:
        doc.setdefault('tables', {})[name] = rows
diff_path = os.path.join(res, 'diff.json')
if os.path.exists(diff_path):
    with open(diff_path, encoding='utf-8') as f:
        doc['diff'] = json.load(f)
with open(out_path, 'w', encoding='utf-8') as f:
    json.dump(doc, f, ensure_ascii=False, indent=1)
    f.write(chr(10))
print('json: ' + out_path)
verdict = doc.get('verdict', {})
if verdict:
    print('verdict: ' + str(verdict))
PY
}

# ==========================================================================
# --selftest：只验证 harness 机制（不产生 fixed-point 证据）
#   T1 asm 确定性（同二进制两次发射）
#   T2 固定路径 as+cc 链接确定性（消除 cc 临时名随机性）
#   T3 差异定位器（注入一行差异，必须定位到该行）
#   T4 状态机（accepted / blocked / broken 三态判定）
#   T5 定点比较成功路径（P1==P2 判 equal；注入差异判 differ）
# ==========================================================================
run_selftest() {
  local st=$WORK/selftest fails=0
  mkdir -p "$st"
  local probe=$ROOT/tests/selfhost/asm_cases/while_sum.py
  [ -f "$probe" ] || probe=$SMOKE_CASE
  say "[selftest] harness 机制自检（不产生 fixed-point 证据）"
  say "  probe: $probe"
  printf 'id%sstate%sevidence\n' "$TAB" "$TAB" > "$RESULTS/selftest.tsv"
  selftest_row() { printf '%s%s%s%s%s\n' "$1" "$TAB" "$2" "$TAB" "$3" >> "$RESULTS/selftest.tsv"; }

  # T1: 同二进制、不同缓存根两次发射 asm 必须逐字节相同
  rm -rf "$WORK/cache/st-a" "$WORK/cache/st-b"
  PYADAMAS_CACHE_DIR=$WORK/cache/st-a "$STAGE0" asm -O2 "$probe" > "$st/a.s" 2> "$st/a.err"
  local rc_a=$?
  PYADAMAS_CACHE_DIR=$WORK/cache/st-b "$STAGE0" asm -O2 "$probe" > "$st/b.s" 2> "$st/b.err"
  local rc_b=$?
  if [ "$rc_a" = "0" ] && [ "$rc_b" = "0" ] && cmp -s "$st/a.s" "$st/b.s"; then
    selftest_row T1_asm_deterministic pass "asm=$(wc -l < "$st/a.s")L"
  else
    selftest_row T1_asm_deterministic FAIL "rc=$rc_a/$rc_b"
    fails=$((fails + 1))
  fi

  # T2: 固定路径 as+cc 链接两次，二进制必须逐字节相同
  if assemble_and_link "$st/a.s" "$st/b1.bin"; then
    as_sha1=$("$st/b1.bin" > /dev/null 2>&1; sha_of "$st/b1.bin")
    if assemble_and_link "$st/a.s" "$st/b2.bin"; then
      if [ "$as_sha1" = "$(sha_of "$st/b2.bin")" ]; then
        selftest_row T2_link_deterministic pass "bin=$(sha_of "$st/b1.bin" | cut -c1-16)"
      else
        selftest_row T2_link_deterministic FAIL "same .s -> different binaries"
        fails=$((fails + 1))
      fi
    else
      selftest_row T2_link_deterministic FAIL "link failed (cc=$(first_line "$GEN/cc.err"))"
      fails=$((fails + 1))
    fi
  else
    selftest_row T2_link_deterministic FAIL "assemble/link failed (as=$(first_line "$GEN/as.err"))"
    fails=$((fails + 1))
  fi

  # T3: 差异定位器——在第 30 行注入一行差异，必须报 first_diff_line=30
  local total_lines
  total_lines=$(wc -l < "$st/a.s")
  if [ "$total_lines" -ge 40 ]; then
    awk -v n=30 'NR==n {print "# SELFTEST-INJECTED-DIFF"; next} {print}' "$st/a.s" > "$st/mut.s"
    locate_diff "$st/a.s" "$st/mut.s" "$st/diff.json" > /dev/null 2>&1 || true
    local got_line got_lines got_hunks
    got_line=$(grep -m1 '"first_diff_line"' "$st/diff.json" 2>/dev/null | cut -d: -f2 | tr -d ' ,')
    got_lines=$(grep -m1 '"diff_lines"' "$st/diff.json" 2>/dev/null | cut -d: -f2 | tr -d ' ,')
    got_hunks=$(grep -m1 '"hunks"' "$st/diff.json" 2>/dev/null | cut -d: -f2 | tr -d ' ,')
    if [ "$got_line" = "30" ] && [ "$got_lines" = "1" ] && [ "$got_hunks" = "1" ]; then
      selftest_row T3_diff_locator pass "line=30 hunks=1"
    else
      selftest_row T3_diff_locator FAIL "line=$got_line lines=$got_lines hunks=$got_hunks"
      fails=$((fails + 1))
    fi
  else
    selftest_row T3_diff_locator FAIL "probe asm too short ($total_lines lines)"
    fails=$((fails + 1))
  fi

  # T4: 状态机
  local s_ok s_block s_broken1 s_broken2
  s_ok=$(classify_state 0 "$st/a.s")
  s_block=$(classify_state 2 "$st/does-not-exist.s")
  s_broken1=$(classify_state 1 "$st/a.s")
  : > "$st/empty.s"
  s_broken2=$(classify_state 0 "$st/empty.s")
  if [ "$s_ok" = "accepted" ] && [ "$s_block" = "blocked" ] && [ "$s_broken1" = "broken" ] && [ "$s_broken2" = "broken" ]; then
    selftest_row T4_state_machine pass "accepted/blocked/broken"
  else
    selftest_row T4_state_machine FAIL "$s_ok/$s_block/$s_broken1/$s_broken2"
    fails=$((fails + 1))
  fi

  # T5: 定点比较成功/失败路径
  cp "$st/a.s" "$st/p1.s"
  cp "$st/a.s" "$st/p2.s"
  if cmp -s "$st/p1.s" "$st/p2.s"; then
    if cmp -s "$st/p1.s" "$st/mut.s"; then
      selftest_row T5_fixedpoint_compare FAIL "mutated file compared equal"
      fails=$((fails + 1))
    else
      selftest_row T5_fixedpoint_compare pass "equal->equal, mutated->differ"
    fi
  else
    selftest_row T5_fixedpoint_compare FAIL "identical copies compared differ"
    fails=$((fails + 1))
  fi

  meta selftest_checks 5
  meta selftest_fail "$fails"
  meta selftest_pass "$([ "$fails" = "0" ] && echo 1 || echo 0)"
  meta verdict.value "$([ "$fails" = "0" ] && echo selftest_pass || echo selftest_fail)"
  say ""
  if [ "$fails" = "0" ]; then
    say "[selftest] 5/5 pass —— harness 机制可运行（asm 确定性 / 固定路径链接 / 差异定位 / 状态机 / 比较路径）"
    json_summary 0
    exit 0
  fi
  say "[selftest] $fails/5 FAIL"
  json_summary 1
  exit 1
}

if [ "$SELFTEST" = "1" ]; then
  run_selftest
fi

# ==========================================================================
# [1/8] 拼接编译器源码（显式文件列表；同 bootstrap_fixedpoint.sh 的 R39 口径）
# ==========================================================================
say "[1/8] amalgamate compiler source -> $SRC"
STAGE_T0=$(now_ns)
printf 'file%slines%sbytes%ssha256\n' "$TAB" "$TAB" "$TAB" > "$RESULTS/amalgam.tsv"
add_src_row() { # path [trim]
  local p=$1 lines bytes
  lines=$(wc -l < "$p")
  bytes=$(wc -c < "$p")
  printf '%s%s%s%s%s%s%s\n' "$p" "$TAB" "$lines" "$TAB" "$bytes" "$TAB" "$(sha_of "$p")" >> "$RESULTS/amalgam.tsv"
}
cut_tail_main() {
  local f=$1 ln
  ln=$(grep -n '^def main() -> int:$' "$f" | head -1 | cut -d: -f1)
  if [ -n "$ln" ]; then head -n $((ln - 1)) "$f"; else cat "$f"; fi
}
if [ -n "$AMALGAM" ]; then
  [ -f "$AMALGAM" ] || die "--amalgam not found: $AMALGAM"
  cp "$AMALGAM" "$SRC" || failrun "cannot copy amalgam: $AMALGAM"
  add_src_row "$AMALGAM"
  meta amalgam.prebuilt 1
  meta amalgam.source_path "$AMALGAM"
else
  {
    cut_tail_main "$ROOT/selfhost/parser.py"
    cat "$ROOT/selfhost/asm_parse.py" "$ROOT/selfhost/asm_analysis.py" "$ROOT/selfhost/asm_emit.py"
    cut_tail_main "$ROOT/selfhost/asm.py"
    cat "$ROOT/selfhost/lower_base.py" "$ROOT/selfhost/lower_expr.py" "$ROOT/selfhost/lower_stmt.py"
    for e in "${EXTRA_SRCS[@]:-}"; do [ -n "$e" ] && cut_tail_main "$e"; done
    cat "$ROOT/selfhost/pa_compiler.py"
  } > "$SRC" || failrun "amalgamation failed"
  for f in "$ROOT/selfhost/parser.py" "$ROOT/selfhost/asm_parse.py" "$ROOT/selfhost/asm_analysis.py" "$ROOT/selfhost/asm_emit.py" "$ROOT/selfhost/asm.py" "$ROOT/selfhost/lower_base.py" "$ROOT/selfhost/lower_expr.py" "$ROOT/selfhost/lower_stmt.py"; do add_src_row "$f"; done
  for e in "${EXTRA_SRCS[@]:-}"; do [ -n "$e" ] && add_src_row "$e"; done
  add_src_row "$ROOT/selfhost/pa_compiler.py"
  meta amalgam.prebuilt 0
fi
AMALG_LINES=$(wc -l < "$SRC")
AMALG_BYTES=$(wc -c < "$SRC")
AMALG_SHA=$(sha_of "$SRC")
meta amalgam.lines "$AMALG_LINES"
meta amalgam.bytes "$AMALG_BYTES"
meta amalgam.sha256 "$AMALG_SHA"
meta amalgam.ms "$(( ($(now_ns) - STAGE_T0) / 1000000 ))"
say "      amalgamated: $AMALG_LINES lines / $AMALG_BYTES bytes sha256=${AMALG_SHA:0:16}..."
say ""
# ==========================================================================
# [2/8] stage1 = stage0(pa 编译器源码)；同路径冷重建确定性
# ==========================================================================
say "[2/8] stage1 = stage0 build $OLEVEL <amalgam>"
STAGE_T0=$(now_ns)
S1=$BIN_DIR/stage1
rm -rf "$CACHE0" && mkdir -p "$CACHE0" || failrun "cannot reset stage0 cache"
B0=$(now_ns)
PYADAMAS_CACHE_DIR="$CACHE0" "$STAGE0" build "$OLEVEL" -o "$BIN_DIR/stage1" "$SRC" 2> "$WORK/s1_build.err" || {
  head -20 "$WORK/s1_build.err" >&2
  failrun "stage0 build of amalgamated compiler failed"
}
B1=$(now_ns)
S1_BYTES=$(wc -c < "$BIN_DIR/stage1")
S1_SHA=$(sha_of "$BIN_DIR/stage1")
say "      stage1: ${S1_BYTES}B sha256=${S1_SHA:0:16}... build=$(( (B1 - B0) / 1000000 ))ms"
# 冷重建：清缓存后同路径再构建一次，要求二进制逐字节相同（stage0 输出确定性的直接证据）
rm -rf "$CACHE0" && mkdir -p "$CACHE0" || failrun "cannot reset stage0 cache"
B2=$(now_ns)
PYADAMAS_CACHE_DIR="$CACHE0" "$STAGE0" build "$OLEVEL" -o "$BIN_DIR/stage1" "$SRC" 2> "$WORK/s1_rebuild.err" || failrun "stage0 rebuild failed"
B3=$(now_ns)
S1_REBUILD_SHA=$(sha_of "$BIN_DIR/stage1")
S1_DET=0
[ "$S1_SHA" = "$S1_REBUILD_SHA" ] && S1_DET=1
say "      rebuild: $(( (B3 - B2) / 1000000 ))ms deterministic=$S1_DET"
if [ "$S1_DET" = "0" ]; then
  failrun "stage0 构建不可复现：同路径冷重建二进制不同（$S1_SHA vs $S1_REBUILD_SHA）"
fi
meta s1_build.ok 1
meta s1_build.bytes "$S1_BYTES"
meta s1_build.sha256 "$S1_SHA"
meta s1_build.ms "$(( (B1 - B0) / 1000000 ))"
meta s1_build.deterministic "$S1_DET"
say ""

# ==========================================================================
# [3/8] stage1 功能冒烟（证明 stage1 二进制可用；失败 = harness/构建问题而非子集缺口）
# ==========================================================================
say "[3/8] stage1 smoke: compile+link+run $SMOKE_CASE"
STAGE_T0=$(now_ns)
SMOKE_MODE="$MODE"
"$S1" "$SMOKE_CASE" "$GEN/s1_smoke.s" "--mode=$MODE" 2> "$WORK/s1_smoke.err"
SMOKE_RC=$?
SMOKE_STATE=$(classify_state "$SMOKE_RC" "$GEN/s1_smoke.s")
if [ "$SMOKE_STATE" != "accepted" ]; then
  # 冒烟用例在所选 mode 下被拒时回退 native（native 子集是 R33+ 的既有能力）
  "$S1" "$SMOKE_CASE" "$GEN/s1_smoke.s" 2> "$WORK/s1_smoke.err"
  SMOKE_RC=$?
  SMOKE_STATE=$(classify_state "$SMOKE_RC" "$GEN/s1_smoke.s")
  SMOKE_MODE=native
fi
if [ "$SMOKE_STATE" != "accepted" ]; then
  failrun "stage1 smoke: state=$SMOKE_STATE rc=$SMOKE_RC err=$(first_line "$WORK/s1_smoke.err")"
fi
assemble_and_link "$GEN/s1_smoke.s" "$GEN/s1_smoke.bin" || failrun "stage1 smoke link failed (as=$(first_line "$GEN/as.err") cc=$(first_line "$GEN/cc.err"))"
"$GEN/s1_smoke.bin" > "$WORK/s1_smoke.out" 2> "$WORK/s1_smoke.run.err"
SMOKE_RUN_RC=$?
python3 "$SMOKE_CASE" > "$WORK/s1_smoke.ref" 2>/dev/null
SMOKE_REF_RC=$?
SMOKE_OUT_OK=0
if [ "$SMOKE_RUN_RC" = "$SMOKE_REF_RC" ] && cmp -s "$WORK/s1_smoke.out" "$WORK/s1_smoke.ref"; then SMOKE_OUT_OK=1; fi
say "      mode=$SMOKE_MODE asm=$(wc -l < "$GEN/s1_smoke.s")L stdout_ok=$SMOKE_OUT_OK rc=$SMOKE_RUN_RC"
if [ "$SMOKE_OUT_OK" != "1" ]; then
  failrun "stage1 smoke: stdout/rc 与 CPython 不一致（stage1 二进制不可用）"
fi
meta s1_smoke.ok 1
meta s1_smoke.mode "$SMOKE_MODE"
meta s1_smoke.rc "$SMOKE_RUN_RC"
meta s1_smoke.ms "$(( ($(now_ns) - STAGE_T0) / 1000000 ))"
say ""
# ==========================================================================
# [4/8] stage1 自编译（P1 = stage1(编译器源码)）：readiness 判定
# ==========================================================================
say "[4/8] stage1 self-apply (mode=$MODE) -> P1"
printf '%s%s%s%s%s%s%s%s%s%s%s%s%s%s%s%s%s\n' "id" "$TAB" "target" "$TAB" "mode" "$TAB" "rc" "$TAB" "asm_bytes" "$TAB" "deterministic" "$TAB" "state" "$TAB" "emit_ms" "$TAB" "first_error" > "$RESULTS/probes.tsv"
PROBE_RC=0; PROBE_STATE=broken; PROBE_ERR=; PROBE_BYTES=0; PROBE_DET=0
probe_emit() { # id mode out
  local id=$1 md=$2 out=$3 t0 t1 rc bytes det=0 state err
  rm -f "$out" "$out.b"
  t0=$(now_ns)
  "$S1" "$SRC" "$out" "--mode=$md" 2> "$WORK/probe.err"
  rc=$?
  t1=$(now_ns)
  state=$(classify_state "$rc" "$out")
  bytes=0; [ -f "$out" ] && bytes=$(wc -c < "$out")
  err=; [ "$state" != "accepted" ] && err=$(first_line "$WORK/probe.err")
  if [ "$state" = "accepted" ]; then
    "$S1" "$SRC" "$out.b" "--mode=$md" 2>/dev/null
    cmp -s "$out" "$out.b" && det=1
    rm -f "$out.b"
  fi
  printf '%s%s%s%s%s%s%s%s%s%s%s%s%s%s%s%s%s\n' "$id" "$TAB" "$SRC" "$TAB" "$md" "$TAB" "$rc" "$TAB" "$bytes" "$TAB" "$det" "$TAB" "$state" "$TAB" "$(( (t1 - t0) / 1000000 ))" "$TAB" "$err" >> "$RESULTS/probes.tsv"
  PROBE_RC=$rc; PROBE_STATE=$state; PROBE_ERR=$err; PROBE_BYTES=$bytes; PROBE_DET=$det
}
P1=$GEN/P1.s
NOT_READY=0
probe_emit "self:$MODE" "$MODE" "$P1"
P1_RC=$PROBE_RC; P1_STATE=$PROBE_STATE; P1_ERR=$PROBE_ERR; P1_BYTES=$PROBE_BYTES; P1_DET=$PROBE_DET
say "      self:$MODE rc=$P1_RC state=$P1_STATE asm_bytes=$P1_BYTES deterministic=$P1_DET"
if [ "$P1_ERR" != "" ]; then say "      first error: $P1_ERR"; fi
if [ "$P1_STATE" = "broken" ]; then
  failrun "stage1 self-apply 状态不自洽（rc=$P1_RC asm_bytes=$P1_BYTES）：既非成功产出也非 fail-closed"
fi
if [ "$P1_STATE" = "accepted" ] && [ "$P1_DET" != "1" ]; then
  failrun "stage1 自编译产物不确定：同一输入两次发射 asm 不同（fixed-point 前置失败）"
fi
if [ "$P1_STATE" = "blocked" ]; then
  NOT_READY=1
  say "      => BLOCKED：stage1 拒绝编译自身（rc=2、0 字节产物 = fail-closed）；stage2 不可达"
  # 其它 mode 的探针仅用于诊断（谁最接近 L5）
  for md in native canonical auto; do
    [ "$md" = "$MODE" ] && continue
    probe_emit "self:$md" "$md" "$GEN/probe_$md.s"
    say "      self:$md rc=$PROBE_RC state=$PROBE_STATE bytes=$PROBE_BYTES <- $PROBE_ERR"
  done
fi
meta s1_selfapply.mode "$MODE"
meta s1_selfapply.rc "$P1_RC"
meta s1_selfapply.asm_bytes "$P1_BYTES"
meta s1_selfapply.deterministic "$P1_DET"
meta s1_selfapply.state "$P1_STATE"
meta s1_selfapply.first_error "$P1_ERR"
meta readiness.ready "$([ "$NOT_READY" = "0" ] && echo 1 || echo 0)"
meta readiness.blocker "$P1_ERR"
say ""
# ==========================================================================
# [5/8] stage2 = as+cc(P1)：第二代编译器 + 冒烟（与 stage1 行为一致）
# ==========================================================================
S2=$BIN_DIR/stage2
P2=$GEN/P2.s
STAGE3=$BIN_DIR/stage3
BIN_EQ=0; FP_EQ=0; CORPUS_DIFF=0; CORPUS_TOTAL=0; CORPUS_COMPARED=0
if [ "$NOT_READY" = "0" ]; then
  say "[5/8] stage2 = as+cc(P1 + rt.o)"
  STAGE_T0=$(now_ns)
  assemble_and_link "$P1" "$S2" || failrun "stage2 link failed (as=$(first_line "$GEN/as.err") cc=$(first_line "$GEN/cc.err"))"
  S2_BYTES=$(wc -c < "$S2")
  S2_SHA=$(sha_of "$S2")
  "$S2" 2> "$WORK/s2_usage.err" > /dev/null
  S2_USAGE_RC=$?
  say "      stage2: ${S2_BYTES}B sha256=${S2_SHA:0:16}... no-arg-rc=$S2_USAGE_RC"
  meta s2_build.ok 1
  meta s2_build.bytes "$S2_BYTES"
  meta s2_build.sha256 "$S2_SHA"
  meta s2_build.usage_rc "$S2_USAGE_RC"
  meta s2_build.ms "$(( ($(now_ns) - STAGE_T0) / 1000000 ))"
  # stage2 冒烟：同一用例的 asm 必须与 stage1 逐字节相同（第二代语义未漂移的直接证据）
  if [ "$SMOKE_MODE" = "$MODE" ]; then
    "$S2" "$SMOKE_CASE" "$GEN/s2_smoke.s" "--mode=$MODE" 2> "$WORK/s2_smoke.err"
  else
    "$S2" "$SMOKE_CASE" "$GEN/s2_smoke.s" 2> "$WORK/s2_smoke.err"
  fi
  S2_SMOKE_RC=$?
  S2_SMOKE_STATE=$(classify_state "$S2_SMOKE_RC" "$GEN/s2_smoke.s")
  S2_SMOKE_OK=0
  if [ "$S2_SMOKE_STATE" = "accepted" ] && cmp -s "$GEN/s1_smoke.s" "$GEN/s2_smoke.s"; then S2_SMOKE_OK=1; fi
  say "      stage2 smoke: state=$S2_SMOKE_STATE asm_equal_s1=$S2_SMOKE_OK"
  meta s2_smoke.ok "$S2_SMOKE_OK"
  meta s2_smoke.state "$S2_SMOKE_STATE"
  if [ "$S2_SMOKE_OK" != "1" ]; then
    if [ "$S2_SMOKE_STATE" = "accepted" ]; then
      locate_diff "$GEN/s1_smoke.s" "$GEN/s2_smoke.s" "$RESULTS/diff_smoke.json" || true
    fi
    failrun "stage2 冒烟失败：第二代编译器的产出于 stage1 不一致（先于 fixed-point 的更强失败）"
  fi
  say ""
  # ========================================================================
  # [6/8] stage2 自编译（P2 = stage2(编译器源码)）
  # ========================================================================
  say "[6/8] stage2 self-apply (mode=$MODE) -> P2"
  STAGE_T0=$(now_ns)
  "$S2" "$SRC" "$P2" "--mode=$MODE" 2> "$WORK/p2.err"
  P2_RC=$?
  P2_STATE=$(classify_state "$P2_RC" "$P2")
  P2_BYTES=0; [ -f "$P2" ] && P2_BYTES=$(wc -c < "$P2")
  P2_ERR=; [ "$P2_STATE" != "accepted" ] && P2_ERR=$(first_line "$WORK/p2.err")
  P2_DET=0
  if [ "$P2_STATE" = "accepted" ]; then
    "$S2" "$SRC" "$GEN/P2b.s" "--mode=$MODE" 2>/dev/null
    cmp -s "$P2" "$GEN/P2b.s" && P2_DET=1
  fi
  say "      self:$MODE rc=$P2_RC state=$P2_STATE asm_bytes=$P2_BYTES deterministic=$P2_DET"
  if [ "$P2_ERR" != "" ]; then say "      first error: $P2_ERR"; fi
  meta s2_selfapply.mode "$MODE"
  meta s2_selfapply.rc "$P2_RC"
  meta s2_selfapply.asm_bytes "$P2_BYTES"
  meta s2_selfapply.deterministic "$P2_DET"
  meta s2_selfapply.state "$P2_STATE"
  meta s2_selfapply.first_error "$P2_ERR"
  meta s2_selfapply.ms "$(( ($(now_ns) - STAGE_T0) / 1000000 ))"
  if [ "$P2_STATE" != "accepted" ]; then
    failrun "stage2 自编译失败（state=$P2_STATE rc=$P2_RC）：stage1 产物链接出的编译器无法编译编译器源码"
  fi
  say ""
  # ========================================================================
  # [7/8] fixed-point 对比：P1 vs P2（主口径）+ stage2 vs stage3（次口径）
  # ========================================================================
  say "[7/8] fixed point: P1 vs P2 (asm, byte-identical)"
  printf 'artifact%spath%slines%sbytes%ssha256%sstate\n' "$TAB" "$TAB" "$TAB" "$TAB" "$TAB" > "$RESULTS/fixedpoint.tsv"
  fp_row() { printf '%s%s%s%s%s%s%s%s%s%s%s\n' "$1" "$TAB" "$2" "$TAB" "$3" "$TAB" "$4" "$TAB" "$5" "$TAB" "$6" >> "$RESULTS/fixedpoint.tsv"; }
  FP_EQ=0
  if cmp -s "$P1" "$P2"; then
    FP_EQ=1
    say "      P1 == P2：$(wc -l < "$P1") 行 asm 逐字节相同（sha256=$(sha_of "$P1" | cut -c1-16)...）"
  else
    say "      P1 != P2：差异定位"
    locate_diff "$P1" "$P2" "$RESULTS/diff.json" || true
    diff -u "$P1" "$P2" > "$RESULTS/diff.patch" 2>/dev/null || true
    FIRST_DIFF=0; DIFF_LINES=0; HUNKS=0; PATH_ONLY=0
    if [ -f "$RESULTS/diff.json" ]; then
      FIRST_DIFF=$(grep -m1 '"first_diff_line"' "$RESULTS/diff.json" | cut -d: -f2 | tr -d ' ,')
      DIFF_LINES=$(grep -m1 '"diff_lines"' "$RESULTS/diff.json" | cut -d: -f2 | tr -d ' ,')
      HUNKS=$(grep -m1 '"hunks"' "$RESULTS/diff.json" | cut -d: -f2 | tr -d ' ,')
      grep -q '"path_only": true' "$RESULTS/diff.json" && PATH_ONLY=1
    fi
    say "      diff: first_line=$FIRST_DIFF diff_lines=$DIFF_LINES hunks=$HUNKS path_only=$PATH_ONLY"
    say "      patch: $RESULTS/diff.patch"
    meta fixedpoint.first_diff_line "$FIRST_DIFF"
    meta fixedpoint.diff_lines "$DIFF_LINES"
    meta fixedpoint.hunks "$HUNKS"
    meta fixedpoint.path_only "$PATH_ONLY"
  fi
  meta fixedpoint.p1_p2_equal "$FP_EQ"
  fp_row P1 "$P1" "$(wc -l < "$P1")" "$(wc -c < "$P1")" "$(sha_of "$P1")" "$([ "$FP_EQ" = "1" ] && echo equal || echo differ)"
  fp_row P2 "$P2" "$(wc -l < "$P2")" "$(wc -c < "$P2")" "$(sha_of "$P2")" "$([ "$FP_EQ" = "1" ] && echo equal || echo differ)"
  # 次口径：stage3 = as+cc(P2)，用与 stage2 相同的固定中间路径，比较二进制
  STAGE_T0=$(now_ns)
  assemble_and_link "$P2" "$STAGE3" || failrun "stage3 link failed (as=$(first_line "$GEN/as.err") cc=$(first_line "$GEN/cc.err"))"
  S3_BYTES=$(wc -c < "$STAGE3")
  S3_SHA=$(sha_of "$STAGE3")
  if cmp -s "$S2" "$STAGE3"; then BIN_EQ=1; fi
  say "      stage3: ${S3_BYTES}B sha256=${S3_SHA:0:16}... stage2==stage3=$BIN_EQ"
  meta s3_build.ok 1
  meta s3_build.bytes "$S3_BYTES"
  meta s3_build.sha256 "$S3_SHA"
  meta fixedpoint.binaries_equal "$BIN_EQ"
  meta s3_build.ms "$(( ($(now_ns) - STAGE_T0) / 1000000 ))"
  fp_row stage2 "$S2" 0 "$S2_BYTES" "$S2_SHA" "$([ "$BIN_EQ" = "1" ] && echo equal || echo differ)"
  fp_row stage3 "$STAGE3" 0 "$S3_BYTES" "$S3_SHA" "$([ "$BIN_EQ" = "1" ] && echo equal || echo differ)"
  if [ "$FP_EQ" = "1" ] && [ "$BIN_EQ" = "0" ]; then
    say "      WARN: asm 相同但二进制不同 —— 链接链不确定性（as/cc/ld 版本或中间路径）"
  fi
  say ""
  # ========================================================================
  # [8/8] 可选：差分语料（stage1 vs stage2 在同一输入上的 asm 对拍）
  # ========================================================================
  if [ -n "$CORPUS_DIR" ]; then
    say "[8/8] corpus cross-check: $CORPUS_DIR (limit $CORPUS_LIMIT)"
    printf 'file%ss1_rc%ss2_rc%sequal%sstate\n' "$TAB" "$TAB" "$TAB" "$TAB" > "$RESULTS/corpus.tsv"
    if [ "$FP_EQ" != "1" ] || [ "$BIN_EQ" != "1" ]; then
      say "      SKIP：fixed point 未成立，差分对拍无意义"
      meta corpus.skipped 1
    else
      meta corpus.skipped 0
      n=0
      for f in "$CORPUS_DIR"/*.py; do
        [ -f "$f" ] || continue
        [ "$n" -ge "$CORPUS_LIMIT" ] && break
        n=$((n + 1))
        CORPUS_TOTAL=$((CORPUS_TOTAL + 1))
        rm -f "$GEN/c1.s" "$GEN/c2.s"
        "$S1" "$f" "$GEN/c1.s" "--mode=$MODE" 2> /dev/null
        c1_rc=$?
        "$S2" "$f" "$GEN/c2.s" "--mode=$MODE" 2> /dev/null
        c2_rc=$?
        state=skip; equal=0
        if [ "$c1_rc" = "0" ] && [ "$c2_rc" = "0" ] && [ -s "$GEN/c1.s" ] && [ -s "$GEN/c2.s" ]; then
          CORPUS_COMPARED=$((CORPUS_COMPARED + 1))
          if cmp -s "$GEN/c1.s" "$GEN/c2.s"; then equal=1; state=equal; else state=differ; CORPUS_DIFF=$((CORPUS_DIFF + 1)); fi
        elif [ "$c1_rc" != "$c2_rc" ]; then
          state=rc_mismatch; CORPUS_DIFF=$((CORPUS_DIFF + 1))
        fi
        rel=${f#"$ROOT"/}
        printf '%s%s%s%s%s%s%s%s%s\n' "$rel" "$TAB" "$c1_rc" "$TAB" "$c2_rc" "$TAB" "$equal" "$TAB" "$state" >> "$RESULTS/corpus.tsv"
      done
      say "      corpus: total=$CORPUS_TOTAL compared=$CORPUS_COMPARED diff=$CORPUS_DIFF"
      meta corpus.total "$CORPUS_TOTAL"
      meta corpus.compared "$CORPUS_COMPARED"
      meta corpus.diff "$CORPUS_DIFF"
    fi
    say ""
  fi
fi
# ==========================================================================
# 汇总 verdict + JSON
# ==========================================================================
RESULT=failed
EXIT_CODE=1
if [ "$NOT_READY" = "1" ]; then
  RESULT=not_ready
  EXIT_CODE=3
elif [ "$FP_EQ" = "1" ] && [ "$BIN_EQ" = "1" ] && [ "$CORPUS_DIFF" = "0" ]; then
  RESULT=verified
  EXIT_CODE=0
elif [ "$FP_EQ" = "1" ] && [ "$BIN_EQ" = "0" ]; then
  RESULT=binary_mismatch
elif [ "$FP_EQ" = "0" ]; then
  RESULT=asm_mismatch
fi
meta verdict.result "$RESULT"
meta verdict.fixed_point "$FP_EQ"
meta verdict.binaries_equal "$BIN_EQ"
meta verdict.corpus_diff "$CORPUS_DIFF"
say "======================================================================="
say "summary"
say "  [1] amalgam          : $AMALG_LINES lines / $AMALG_BYTES bytes sha256=${AMALG_SHA:0:16}..."
say "  [2] stage1 build     : ${S1_BYTES}B sha256=${S1_SHA:0:16}... deterministic=$S1_DET"
if [ "$NOT_READY" = "0" ]; then
  say "  [3] stage1 smoke     : mode=$SMOKE_MODE stdout_ok=$SMOKE_OUT_OK"
  say "  [4] stage1 selfapply : state=$P1_STATE asm=${P1_BYTES}B det=$P1_DET"
  say "  [5] stage2 build     : ${S2_BYTES}B smoke_ok=$S2_SMOKE_OK"
  say "  [6] stage2 selfapply : state=$P2_STATE asm=${P2_BYTES}B det=$P2_DET"
  say "  [7] fixed point     : P1==P2=$FP_EQ asm->bin stage2==stage3=$BIN_EQ"
  [ -n "$CORPUS_DIR" ] && say "  [8] corpus           : total=$CORPUS_TOTAL compared=$CORPUS_COMPARED diff=$CORPUS_DIFF"
else
  say "  [3] stage1 smoke     : mode=$SMOKE_MODE stdout_ok=$SMOKE_OUT_OK"
  say "  [4] stage1 selfapply : BLOCKED（fail-closed；stage2 不可达，R40 预期状态）"
fi
say "  json               : $JSON_PATH"
say "  docs               : docs/arch/94-r40-stage2-prep.md"
case "$RESULT" in
  verified) say "RESULT: OK（stage2 fixed-point 已验证：P1==P2、stage2==stage3）" ;;
  not_ready) say "RESULT: NOT READY（stage1 无法自编译；fail-closed 自洽。缺口见 probes.tsv / docs §6）" ;;
  asm_mismatch) say "RESULT: FAIL（stage2 可达但 P1!=P2：自举产物未达不动点；差异见 diff.patch）" ;;
  binary_mismatch) say "RESULT: FAIL（asm 一致但 stage2/stage3 二进制不同：链接确定性缺口）" ;;
  *) say "RESULT: FAIL" ;;
esac
if [ "$EXIT_CODE" = "3" ] && [ "$REQUIRE_FP" = "1" ]; then
  say "  (--require-fixedpoint：未就绪按失败处理)"
  json_summary 1
  exit 1
fi
if [ "$EXIT_CODE" = "3" ] && [ "$EXPECT_NOT_READY" = "1" ]; then
  json_summary 0
  exit 0
fi
json_summary "$EXIT_CODE"
exit "$EXIT_CODE"

