#!/usr/bin/env bash
# tests/cache_key_test.sh -- P1-2b: cache-key behavior regression (upgrades static reconciliation to 'flipping a switch must miss')
#
# Background:
#   tools/config_registry.def declares PYADAMAS_* switches with affects_codegen=1 + cache=key
#   that must enter module cache identity (toolchain_id() in src/driver/build_cache.cpp).
#   tools/check_config_registry.py only does **static text reconciliation** (name appears in cache key code => pass);
#   this script does **behavior verification**: uses an isolated PYADAMAS_CACHE_DIR to observe real hit/miss; a missing key must go red.
#
# Verification sequence per switch (`build -v` stderr: `note: building module` / `note: cached module`;
# PYADAMAS_NO_PROGCACHE=1 throughout so whole-program artifact cache does not interfere):
#   (1) first build on empty cache -> must miss (building)     ; otherwise cache isolation/probe is broken
#   (2) rebuild with same input     -> must hit  (cached)      ; otherwise baseline cache is unstable and cannot judge
#   (3) rebuild with flipped switch -> **must miss**           ; core assertion: cache key covers that switch
#   (4) rebuild with switch removed-> succeeds and artifact is **byte-identical** to baseline; behavior back to baseline
#   (5) rebuild with switch removed again -> must hit         ; cache realigns with baseline
#
# Usage:
#   bash tests/cache_key_test.sh              # default: representative subset (~3s, hard budget <60s)
#   bash tests/cache_key_test.sh --full       # all affects_codegen=1 env entries (~10s)
#   bash tests/cache_key_test.sh --selftest   # injected self-check: simulated missing key must go red (no C++ changes)
#   bash tests/cache_key_test.sh --list       # list all entries, the flip value used, and skip reasons
#   bash tests/cache_key_test.sh --only NAME[,NAME=VALUE...]
#   bash tests/cache_key_test.sh --def FILE   # alternate registry (self-test/experiment)
#   bash tests/cache_key_test.sh --bin PATH   # compiler path (same as PYADAMAS_BIN)
#
# Environment:
#   PYADAMAS_BIN   compiler path; defaults to $ROOT/build/lead/pyadamas, falls back to build/dev/pyadamas
#   KEEP_TMP=1     keep the temp dir (failures keep it automatically and print the path)
#
# Position: **intentionally not in the --quick gate** (needs real compile+link). Suggest hooking tools/checkall.sh --full,
# or run standalone after changing src/driver/build_cache.cpp / tools/config_registry.def:
#   bash tests/cache_key_test.sh --full
#
# Exit code: 0 all pass / 1 any failure / 2 usage or environment error
set -u

SELF="${BASH_SOURCE[0]}"
SCRIPT=$(cd "$(dirname "$SELF")" && pwd)/$(basename "$SELF")
ROOT=$(cd "$(dirname "$SCRIPT")/.." && pwd)

usage() {
    awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "$SCRIPT"
}

die() {
    echo "cache_key_test: FAIL：$*" >&2
    exit 2
}

# -- argument parsing --
MODE=default
DO_SELFTEST=0
DO_LIST=0
ONLY_RAW=''
DEF=''
BIN_ARG=''
while [ $# -gt 0 ]; do
    case "$1" in
        --full) MODE=full ;;
        --selftest) DO_SELFTEST=1 ;;
        --list) DO_LIST=1 ;;
        --def) shift; DEF=${1:?--def 需要一个 .def 路径} ;;
        --def=*) DEF=${1#*=} ;;
        --bin) shift; BIN_ARG=${1:?--bin 需要一个编译器路径} ;;
        --bin=*) BIN_ARG=${1#*=} ;;
        --only) shift; ONLY_RAW=${1:?--only 需要一个开关名} ;;
        --only=*) ONLY_RAW=${1#*=} ;;
        -h|--help) usage; exit 0 ;;
        -*) echo "cache_key_test: 未知参数 $1" >&2; usage >&2; exit 2 ;;
        *)
            if [ -z "$BIN_ARG" ]; then BIN_ARG=$1
            else echo "cache_key_test: 多余的位置参数 $1" >&2; exit 2; fi ;;
    esac
    shift
done

# -- env sanitization: clear externally injected PYADAMAS_*, keep the baseline reproducible --
ENV_BIN=${PYADAMAS_BIN:-}
sanitize_pyadamas_env() {
    local k
    while IFS= read -r k; do
        case "$k" in
            PYADAMAS_BIN) : ;;    # saved earlier into ENV_BIN
            *) unset "$k" 2>/dev/null || true ;;
        esac
    done < <(env | awk -F= '/^PYADAMAS_[A-Za-z0-9_]+=/ {print $1}')
}
sanitize_pyadamas_env

DEF=${DEF:-$ROOT/tools/config_registry.def}
[ -f "$DEF" ] || die "注册表不存在：$DEF"

# -- parse .def: take entries with affects_codegen=1 (5th column) --
# Outputs 5 TAB-separated columns: name kind cache default category
parse_def_entries() {
    awk -F'|' '
        function trim(s) { gsub(/^[[:space:]]+|[[:space:]]+$/, "", s); return s }
        {
            line = $0
            sub(/^[[:space:]]+/, "", line)
            if (line == "" || substr(line, 1, 1) == "#") next
            n = split($0, f, "|")
            if (n < 6) next
            name = trim(f[1]); kind = trim(f[2]); category = trim(f[3])
            defval = trim(f[4]); codegen = trim(f[5]); cache = trim(f[6])
            if (name !~ /^PYADAMAS_[A-Za-z0-9_]+$/) next
            if (codegen != "1") next
            printf "%s\t%s\t%s\t%s\t%s\n", name, kind, cache, defval, category
        }' "$1"
}

declare -A KIND=() CACHE=() DEFVAL=() CATEGORY=()
ALL_NAMES=()
load_def() {
    local name kind cache defval category
    while IFS=$'\t' read -r name kind cache defval category; do
        [ -n "$name" ] || continue
        ALL_NAMES+=("$name")
        KIND[$name]=$kind
        CACHE[$name]=$cache
        DEFVAL[$name]=$defval
        CATEGORY[$name]=$category
    done < <(parse_def_entries "$DEF")
    [ ${#ALL_NAMES[@]} -gt 0 ] || die "$DEF 里没有 affects_codegen=1 的条目"
}
load_def

has_entry() {
    local want=$1 n
    for n in "${ALL_NAMES[@]}"; do
        [ "$n" = "$want" ] && return 0
    done
    return 1
}

# Flipability: only env can be flipped at runtime; cache=gap is a registered gap and is skipped (static gate judges separately).
testable_reason() { # Prints 'testable' or the skip reason
    local n=$1
    case "${KIND[$n]}" in
        env) ;;
        *) echo "kind=${KIND[$n]}（编译期宏，运行时无法翻转）"; return ;;
    esac
    case "${CACHE[$n]}" in
        key|manifest) echo testable ;;
        gap) echo "cache=gap（.def 已登记的已知缺口；check_config_registry.py --strict 判红）" ;;
        *) echo "cache=${CACHE[$n]}（未知分类）" ;;
    esac
}

# -- flip value per switch --
# Rule: flip to the side opposite to the **effective default** under -O2; value mode gets a number/path, presence mode gets 1.
# Add a line here for each new codegen switch (missing ones fall through to the heuristic below with a NOTE).
flip_value() {
    local n=$1
    case "$n" in
        PYADAMAS_ALIGN_CHECK)        echo 1 ;;   # default off, presence
        PYADAMAS_APPEND_FILL_HEAP)   echo 0 ;;   # default on -> =0 falls back (R12)
        PYADAMAS_AVX2)               echo 0 ;;   # default on
        PYADAMAS_AVX512)             echo 0 ;;   # default on
        PYADAMAS_BCE)                echo 1 ;;   # R2b bounds-elimination extension, default off, presence
        PYADAMAS_BORROW_OPT)         echo 1 ;;   # only on by default at -O3, off at -O2
        PYADAMAS_CDECL_CPP)          echo cc ;;  # explicitly set to default value: unset->set must change cache identity
        PYADAMAS_CC_FLAGS)           echo -g ;;  # value is a valid cc flags string; "1" is not a cc arg and would fail to compile
        PYADAMAS_DEVIRT_VCALL)       echo 1 ;;   # default off, presence switch (changes asm)
        PYADAMAS_EXC_DIRECT)         echo 1 ;;
        PYADAMAS_FORCE_UNKNOWN_INDEX) echo 1 ;;
        PYADAMAS_GC_BARRIER)         echo 1 ;;
        PYADAMAS_INLINE_OPT)         echo 1 ;;   # same as above (on at -O3)
        PYADAMAS_INLINE_STRDICT)     echo 0 ;;   # default on (since R4b), =0 falls back -> presence switch (changes asm)
        PYADAMAS_JOBS_EMIT)          echo 3 ;;   # 0->3: mode bits enter toolchain_id (P2-S2)
        PYADAMAS_LANG_GAPS)          echo 1 ;;
        PYADAMAS_LIST_SUFFIX)        echo 1 ;;   # same as above (on at -O3)
        PYADAMAS_LOOP_OPT)           echo 0 ;;   # numeric mask, default 3
        PYADAMAS_NANBOX)             echo 1 ;;
        PYADAMAS_NANBOX_IMM)         echo 1 ;;
        PYADAMAS_NANBOX_INT_TAG)     echo 1 ;;
        PYADAMAS_NANBOX_TAGS)        echo 1 ;;
        PYADAMAS_NO_BOUNDS)          echo 1 ;;   # historical silent-wrong-value switch: must miss
        PYADAMAS_NO_FPLIVE)          echo 1 ;;
        PYADAMAS_NO_RA)              echo 1 ;;
        PYADAMAS_RA_OPT)             echo 1 ;;
        PYADAMAS_RA_POOLCAP)         echo 2 ;;   # numeric
        PYADAMAS_STR_IADD)           echo 0 ;;   # on by default since -O2
        PYADAMAS_TYPE_TAGS)          echo 0 ;;   # default auto (effectively on under local -O2)
        PYADAMAS_VECT)               echo 0 ;;   # default on (task example)
        PYADAMAS_VECT_FASTFLOAT)     echo 1 ;;
        *)
            local v
            v=$(default_flip_value "${DEFVAL[$n]}")
            echo "cache_key_test: NOTE：$n 不在显式翻转表，按 default='${DEFVAL[$n]}' 推断翻转值 $v" >&2
            echo "$v"
            ;;
    esac
}

# Heuristic for unregistered switches: off/unset/auto/empty -> 1 (enabled); on -> 0 (disabled); contains digits -> 0.
default_flip_value() {
    local d=$1
    case "$d" in
        off*|未设*|未定义*|n-a|auto*|'') echo 1 ;;
        on*) echo 0 ;;
        *[0-9]*) echo 0 ;;
        *) echo 1 ;;
    esac
}

# Default (fast) subset: covers value mode / presence mode / default on->off / numeric / diagnostics-but-changes-asm shapes.
DEFAULT_CASES=(
    'PYADAMAS_VECT=0'        # value mode, default on (task example)
    'PYADAMAS_NO_BOUNDS=1'   # presence mode; the one that silently had wrong values
    'PYADAMAS_AVX2=0'        # default on -> off
    'PYADAMAS_LOOP_OPT=0'    # numeric mask
    'PYADAMAS_ALIGN_CHECK=1' # diagnostic but changes asm (just added to cache key in P1)
    'PYADAMAS_EXC_DIRECT=1'  # experimental presence switch
)

is_default_entry() {
    local want=$1 spec
    for spec in "${DEFAULT_CASES[@]}"; do
        [ "${spec%%=*}" = "$want" ] && return 0
    done
    return 1
}

print_list() {
    local n reason v mark
    local testable=0 skipped=0
    echo "codegen=1 条目（$DEF）：共 ${#ALL_NAMES[@]} 个"
    for n in "${ALL_NAMES[@]}"; do
        reason=$(testable_reason "$n")
        if [ "$reason" = testable ]; then
            v=$(flip_value "$n")
            mark=' '
            is_default_entry "$n" && mark='*'
            printf '  %s %-38s kind=%-4s cache=%-8s category=%-11s default=%-22s 翻转值=%s\n' \
                "$mark" "$n" "${KIND[$n]}" "${CACHE[$n]}" "${CATEGORY[$n]}" "${DEFVAL[$n]}" "$v"
            testable=$((testable + 1))
        else
            printf '  - %-38s SKIP：%s\n' "$n" "$reason"
            skipped=$((skipped + 1))
        fi
    done
    echo "  （*=默认子集；可翻转 $testable 个，跳过 $skipped 个）"
}

if [ "$DO_LIST" = 1 ]; then
    print_list
    exit 0
fi

# -- resolve compiler path --
BIN=${BIN_ARG:-$ENV_BIN}
if [ -z "$BIN" ]; then
    for cand in "$ROOT/build/lead/pyadamas" "$ROOT/build/dev/pyadamas"; do
        if [ -x "$cand" ]; then BIN=$cand; break; fi
    done
fi
[ -n "$BIN" ] || die "找不到 pyadamas；用 --bin PATH 或 PYADAMAS_BIN 指定"
[ -x "$BIN" ] || die "编译器不存在或不可执行：$BIN"

# -- self-test: verify a 'missing cache key' always goes red here --
run_selftest() {
    local st rc fail_n=0 pass_n=0
    st=$(mktemp -d "${TMPDIR:-/tmp}/pyadamas-cachekey-selftest.XXXXXX") || die "mktemp 失败"
    # Child script TMPDIR points under st: failed counterexamples keep their temp dirs, cleaned with st, never polluting /tmp.
    mkdir -p "$st/tmp"
    echo "── selftest：验证「缓存键漏项必须报红」 ──"

    echo "  [1/2] 正例：真实注册表里的 PYADAMAS_VECT=0 必须绿"
    if TMPDIR="$st/tmp" "$SCRIPT" --bin "$BIN" --def "$DEF" --only PYADAMAS_VECT >"$st/pos.out" 2>&1; then
        if grep -q 'ok   \[PYADAMAS_VECT=0\]' "$st/pos.out"; then
            echo "    PASS（rc=0，用例 ok）"; pass_n=$((pass_n + 1))
        else
            echo "    FAIL（rc=0 但输出缺少 ok 行）"; sed 's/^/      /' "$st/pos.out"
            fail_n=$((fail_n + 1))
        fi
    else
        rc=$?
        echo "    FAIL（期望 rc=0，实得 rc=$rc）"; tail -20 "$st/pos.out" | sed 's/^/      /'
        fail_n=$((fail_n + 1))
    fi

    # Counterexample: append a switch to a .def copy that declares cache=key but the compiler never reads.
    # Flipping it does not change cache identity (whole-program cache is off and it is not in module manifest) -> build hits cache,
    # so the script must go red and print the switch name + evidence. Equivalent to dropping a switch from toolchain_id().
    echo "  [2/2] 反例：注入 PYADAMAS_CACHEKEY_SELFTEST（模拟缓存键漏项）必须红"
    local fake_def="$st/def_missing_key.def"
    cp "$DEF" "$fake_def"
    printf '%s\n' 'PYADAMAS_CACHEKEY_SELFTEST | env | diagnostic | off | 1 | key | - | selftest 注入：模拟缓存键漏项' >> "$fake_def"
    if TMPDIR="$st/tmp" "$SCRIPT" --bin "$BIN" --def "$fake_def" --only PYADAMAS_CACHEKEY_SELFTEST >"$st/neg.out" 2>&1; then
        echo "    FAIL（漏键场景竟然绿了：脚本检测不到漏键）"; tail -20 "$st/neg.out" | sed 's/^/      /'
        fail_n=$((fail_n + 1))
    else
        rc=$?
        if [ "$rc" -eq 1 ] && grep -q 'FAIL \[PYADAMAS_CACHEKEY_SELFTEST=1\]' "$st/neg.out" \
           && grep -q '全缓存命中' "$st/neg.out"; then
            echo "    PASS（rc=1，失败行点名该开关并给出全缓存命中证据）"; pass_n=$((pass_n + 1))
        else
            echo "    FAIL（rc=$rc，但缺少预期的失败行/证据）"; tail -20 "$st/neg.out" | sed 's/^/      /'
            fail_n=$((fail_n + 1))
        fi
    fi

    rm -rf "$st"
    if [ "$fail_n" -eq 0 ]; then
        echo "selftest: OK（$pass_n/2 个断言通过）"
        return 0
    fi
    echo "selftest: FAIL（$fail_n/2 个断言失败）"
    return 1
}

if [ "$DO_SELFTEST" = 1 ]; then
    run_selftest
    exit $?
fi

# -- temp workspace and test sources --
TMP=$(mktemp -d "${TMPDIR:-/tmp}/pyadamas-cachekey.XXXXXX") || die "mktemp 失败"
PASS_N=0
FAIL_N=0
FAIL_LIST=()
SKIP_NAMES=()
cleanup() {
    local keep=${KEEP_TMP:-0}
    if [ "$keep" != 1 ] && [ "${FAIL_N:-0}" -gt 0 ]; then keep=1; fi
    if [ "$keep" = 1 ]; then
        echo "cache_key_test: 临时目录保留在 $TMP（KEEP_TMP=1 或本运行有失败）"
    else
        rm -rf "$TMP"
    fi
}
trap cleanup EXIT

SRC="$TMP/prog.py"
cat > "$SRC" <<'PYEOF'
def add(a: int, b: int) -> int:
    t = 0
    for i in range(3):
        t += a * b + i
    return t

xs = [1, 2, 3]
print(add(xs[0], xs[2]))
PYEOF

# -- single build --
# run_build <cache_dir> <output> <log> [VAR=VAL...]
run_build() {
    local cache=$1 out=$2 log=$3
    shift 3
    local -a envs=(
        PYADAMAS_CACHE_DIR="$cache"
        PYADAMAS_NO_PROGCACHE=1
        PYADAMAS_CACHE_MAX_ENTRIES=0
        PYADAMAS_CACHE_MAX_MB=0
    )
    if command -v timeout >/dev/null 2>&1; then
        env "${envs[@]}" "$@" timeout 120 "$BIN" build -v -O2 -o "$out" "$SRC" >"$log" 2>&1
    else
        env "${envs[@]}" "$@" "$BIN" build -v -O2 -o "$out" "$SRC" >"$log" 2>&1
    fi
}

saw_building() { grep -q 'note: building module' "$1"; }
saw_cached()   { grep -q 'note: cached module' "$1"; }

# -- failure evidence --
case_fail() { # case_fail <title> <log> [note]
    local title=$1 log=$2 note=${3:-}
    FAIL_N=$((FAIL_N + 1))
    FAIL_LIST+=("${CUR_NAME}=${CUR_VALUE}：$title")
    echo "  FAIL [${CUR_NAME}=${CUR_VALUE}] $title"
    [ -n "$note" ] && echo "       说明：$note"
    echo "       缓存目录：$CUR_CACHE"
    echo "       构建日志：$log"
    if [ -s "$log" ]; then
        echo "       日志末尾："
        tail -n 6 "$log" | sed 's/^/         /'
    else
        echo "       日志末尾：（空）"
    fi
    echo "       复现：env PYADAMAS_CACHE_DIR='$CUR_CACHE' PYADAMAS_NO_PROGCACHE=1 '${CUR_NAME}=${CUR_VALUE}' '$BIN' build -v -O2 -o /tmp/pyadamas-flip '$SRC'"
}

# -- complete verification sequence for one switch --
run_case() {
    CUR_NAME=$1
    CUR_VALUE=$2
    local tag=${CUR_NAME#PYADAMAS_}
    CUR_CACHE="$TMP/cases/$tag/cache"
    local outdir="$TMP/cases/$tag/out"
    local base_bin="$outdir/base" flip_bin="$outdir/flip" revert_bin="$outdir/revert" rebase_bin="$outdir/rebase"
    local log rc
    mkdir -p "$CUR_CACHE" "$outdir"

    # (1) first build on empty cache: must rebuild
    log="$TMP/cases/$tag/01-baseline.log"
    run_build "$CUR_CACHE" "$base_bin" "$log"
    rc=$?
    if [ "$rc" -ne 0 ]; then case_fail "基线构建失败（rc=$rc）" "$log"; return; fi
    if ! saw_building "$log"; then
        case_fail "基线构建没有触发重编（缓存探测机制失效：缓存目录未隔离？）" "$log"; return
    fi

    # (2) rebuild with same input: must hit
    log="$TMP/cases/$tag/02-warm.log"
    run_build "$CUR_CACHE" "$base_bin" "$log"
    rc=$?
    if [ "$rc" -ne 0 ]; then case_fail "基线第二次构建失败（rc=$rc）" "$log"; return; fi
    if ! saw_cached "$log"; then
        case_fail "基线第二次构建未命中缓存（缓存不稳定，本开关无法判定）" "$log"; return
    fi

    # (3) rebuild with flipped switch: core assertion -- must miss
    log="$TMP/cases/$tag/03-flip.log"
    run_build "$CUR_CACHE" "$flip_bin" "$log" "$CUR_NAME=$CUR_VALUE"
    rc=$?
    if [ "$rc" -ne 0 ]; then
        case_fail "翻转 ${CUR_NAME}=${CUR_VALUE} 后编译失败（rc=$rc；该值可能不适合本环境/本用例）" "$log"
        return
    fi
    if saw_cached "$log"; then
        case_fail "翻转后仍然全缓存命中 —— 缓存键未覆盖该开关（或 .def 条目登记有误）" "$log" \
            "期望 stderr 出现 'note: building module'（重编），实际出现 'note: cached module'（命中）"
        return
    fi
    if ! saw_building "$log"; then
        case_fail "翻转后的构建日志既无 building module 也无 cached module（无法判定）" "$log"
        return
    fi

    # (4) rebuild with switch removed: must succeed and artifact is byte-identical to baseline (behavior returns to baseline)
    log="$TMP/cases/$tag/04-revert.log"
    run_build "$CUR_CACHE" "$revert_bin" "$log"
    rc=$?
    if [ "$rc" -ne 0 ]; then case_fail "去掉开关后编译失败（rc=$rc）" "$log"; return; fi
    if ! cmp -s "$base_bin" "$revert_bin"; then
        case_fail "去掉开关后产物与基线不一致（行为未回到基线）" "$log" \
            "逐字节比较：'$base_bin' vs '$revert_bin'"
        return
    fi

    # (5) build again: cache must realign with baseline
    log="$TMP/cases/$tag/05-rebase.log"
    run_build "$CUR_CACHE" "$rebase_bin" "$log"
    rc=$?
    if [ "$rc" -ne 0 ]; then case_fail "回退后第三次构建失败（rc=$rc）" "$log"; return; fi
    if ! saw_cached "$log"; then
        case_fail "回退后缓存未重新对齐基线（第三次构建未命中）" "$log"; return
    fi

    PASS_N=$((PASS_N + 1))
    echo "  ok   [${CUR_NAME}=${CUR_VALUE}] 基线→hit / 翻转→miss / 回退→字节一致 / 再编→hit"
}

# -- case selection --
CASE_SPECS=()
if [ -n "$ONLY_RAW" ]; then
    MODE=only
    ONLY_LIST=()
    IFS=',' read -r -a ONLY_LIST <<< "$ONLY_RAW"
    for spec in "${ONLY_LIST[@]}"; do
        [ -n "$spec" ] || continue
        if [ "${spec#*=}" != "$spec" ]; then
            name=${spec%%=*}
            value=${spec#*=}
        else
            name=$spec
            value=''
        fi
        has_entry "$name" || die "--only 的 $name 不在 $DEF 的 affects_codegen=1 条目里"
        [ -n "$value" ] || value=$(flip_value "$name")
        reason=$(testable_reason "$name")
        if [ "$reason" != testable ]; then
            SKIP_NAMES+=("$name")
            echo "  skip [$name] $reason"
            continue
        fi
        CASE_SPECS+=("$name=$value")
    done
elif [ "$MODE" = full ]; then
    for name in "${ALL_NAMES[@]}"; do
        reason=$(testable_reason "$name")
        if [ "$reason" = testable ]; then
            CASE_SPECS+=("$name=$(flip_value "$name")")
        else
            SKIP_NAMES+=("$name")
            echo "  skip [$name] $reason"
        fi
    done
else
    for spec in "${DEFAULT_CASES[@]}"; do
        name=${spec%%=*}
        has_entry "$name" || die "默认子集的 $name 不在 $DEF 里（脚本漂移，请更新 DEFAULT_CASES）"
        reason=$(testable_reason "$name")
        [ "$reason" = testable ] || die "默认子集的 $name 当前不可翻转：$reason"
        CASE_SPECS+=("$spec")
    done
fi
[ ${#CASE_SPECS[@]} -gt 0 ] || die "没有可跑的开关"

SKIP_N=${#SKIP_NAMES[@]}
echo "cache_key_test: 编译器=$BIN"
echo "cache_key_test: 注册表=$DEF 模式=$MODE 开关=${#CASE_SPECS[@]} 个 跳过=$SKIP_N 个"
[ "$MODE" = default ] && echo "  （默认子集；--full 覆盖全部 ${#ALL_NAMES[@]} 个；--list 看明细）"

T_START=$(date +%s)
for spec in "${CASE_SPECS[@]}"; do
    run_case "${spec%%=*}" "${spec#*=}"
done
ELAPSED=$(( $(date +%s) - T_START ))

if [ "$FAIL_N" -eq 0 ]; then
    echo "cache_key_test: OK（模式=$MODE，通过 $PASS_N / 跳过 $SKIP_N，用时 ${ELAPSED}s）"
    exit 0
fi
echo "cache_key_test: FAIL（失败 $FAIL_N / 通过 $PASS_N / 跳过 $SKIP_N，用时 ${ELAPSED}s）"
echo "  失败明细："
for item in "${FAIL_LIST[@]}"; do echo "    - $item"; done
exit 1
