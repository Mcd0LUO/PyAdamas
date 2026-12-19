#!/usr/bin/env bash
# tests/cache_key_test.sh —— P1-2b：缓存键行为回归（把「静态对账」升级成「翻转开关必 miss」）
#
# 背景：
#   tools/config_registry.def 用「affects_codegen=1 + cache=key」声明 PYADAMAS_* 开关
#   必须进模块缓存身份（src/driver/build_cache.cpp 的 toolchain_id()）。
#   tools/check_config_registry.py 只做**静态文本对账**（名字出现在缓存键代码里即通过）；
#   本脚本做**行为验证**：用隔离的 PYADAMAS_CACHE_DIR 观察真实 hit/miss，漏键必报红。
#
# 每个开关的验证序列（`build -v` 的 stderr：`note: building module` / `note: cached module`；
# 全程 PYADAMAS_NO_PROGCACHE=1，排除整程序产物缓存对判定的干扰）：
#   ① 空缓存首编       → 必须 miss（building）      ；否则缓存隔离/探测失效
#   ② 同输入再编       → 必须 hit （cached）        ；否则基线缓存不稳定，无法判定
#   ③ 翻转开关再编     → **必须 miss**              ；核心断言：缓存键覆盖该开关
#   ④ 去掉开关再编     → 成功且产物与基线**逐字节相同**；行为回到基线
#   ⑤ 去掉开关再编一遍 → 必须 hit                   ；缓存重新对齐基线
#
# 用法：
#   bash tests/cache_key_test.sh              # 默认：代表性子集（约 3s，硬性目标 <60s）
#   bash tests/cache_key_test.sh --full       # 全部 affects_codegen=1 的 env 条目（约 10s）
#   bash tests/cache_key_test.sh --selftest   # 注入式自检：模拟漏键必须报红（不动 C++）
#   bash tests/cache_key_test.sh --list       # 列出全部条目、将用的翻转值、跳过原因
#   bash tests/cache_key_test.sh --only NAME[,NAME=VALUE...]
#   bash tests/cache_key_test.sh --def FILE   # 替代注册表（自测/实验用）
#   bash tests/cache_key_test.sh --bin PATH   # 编译器路径（等价 PYADAMAS_BIN）
#
# 环境变量：
#   PYADAMAS_BIN   编译器路径；默认 $ROOT/build/lead/pyadamas，回退 build/dev/pyadamas
#   KEEP_TMP=1     保留临时目录（失败时也会自动保留并打印路径）
#
# 定位：**刻意不进 --quick 闸门**（要真实编译+链接）。建议挂 tools/checkall.sh --full，
# 或在改动 src/driver/build_cache.cpp / tools/config_registry.def 后独立跑：
#   bash tests/cache_key_test.sh --full
#
# 退出码：0 全过 / 1 有失败 / 2 用法或环境错误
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

# ── 参数解析 ────────────────────────────────────────────────────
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

# ── 环境消毒：清掉外部注入的 PYADAMAS_*，保证基线可复现 ──────────
ENV_BIN=${PYADAMAS_BIN:-}
sanitize_pyadamas_env() {
    local k
    while IFS= read -r k; do
        case "$k" in
            PYADAMAS_BIN) : ;;    # 已提前保存到 ENV_BIN
            *) unset "$k" 2>/dev/null || true ;;
        esac
    done < <(env | awk -F= '/^PYADAMAS_[A-Za-z0-9_]+=/ {print $1}')
}
sanitize_pyadamas_env

DEF=${DEF:-$ROOT/tools/config_registry.def}
[ -f "$DEF" ] || die "注册表不存在：$DEF"

# ── 解析 .def：取 affects_codegen=1（第 5 列）的条目 ─────────────
# 输出 5 列（TAB 分隔）：name kind cache default category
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

# 可翻转性判定：env 才能运行时翻转；cache=gap 是已登记缺口，跳过（静态闸门另判）。
testable_reason() { # 打印 'testable' 或跳过原因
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

# ── 每个开关的翻转值 ────────────────────────────────────────────
# 原则：切到与 -O2 下的**有效默认**相反的一侧；值模式给数值/路径，存在性模式给 1。
# 新增 codegen 开关时在这里补一行（漏补会走下面的启发式并打 NOTE）。
flip_value() {
    local n=$1
    case "$n" in
        PYADAMAS_ALIGN_CHECK)        echo 1 ;;   # 默认 off，存在性
        PYADAMAS_APPEND_FILL_HEAP)   echo 0 ;;   # 默认 on → =0 回退（R12）
        PYADAMAS_AVX2)               echo 0 ;;   # 默认 on
        PYADAMAS_AVX512)             echo 0 ;;   # 默认 on
        PYADAMAS_BCE)                echo 1 ;;   # R2b 边界消除扩展，默认 off，存在性
        PYADAMAS_BORROW_OPT)         echo 1 ;;   # -O3 才默认开，-O2 下 off
        PYADAMAS_CDECL_CPP)          echo cc ;;  # 显式设为默认值：unset→set 必须改变缓存身份
        PYADAMAS_CC_FLAGS)           echo -g ;;  # 值是一串合法 cc flags；"1" 不是 cc 参数会编译失败
        PYADAMAS_DEVIRT_VCALL)       echo 1 ;;   # 默认 off，存在性开关（改 asm）
        PYADAMAS_EXC_DIRECT)         echo 1 ;;
        PYADAMAS_FORCE_UNKNOWN_INDEX) echo 1 ;;
        PYADAMAS_GC_BARRIER)         echo 1 ;;
        PYADAMAS_INLINE_OPT)         echo 1 ;;   # 同上（-O3 开）
        PYADAMAS_INLINE_STRDICT)     echo 0 ;;   # 默认 on（R4b 起），=0 回退 → 存在性开关（改 asm）
        PYADAMAS_JOBS_EMIT)          echo 3 ;;   # 0→3：模式位进 toolchain_id（P2-S2）
        PYADAMAS_LANG_GAPS)          echo 1 ;;
        PYADAMAS_LIST_SUFFIX)        echo 1 ;;   # 同上（-O3 开）
        PYADAMAS_LOOP_OPT)           echo 0 ;;   # 数值掩码，默认 3
        PYADAMAS_NANBOX)             echo 1 ;;
        PYADAMAS_NANBOX_IMM)         echo 1 ;;
        PYADAMAS_NANBOX_INT_TAG)     echo 1 ;;
        PYADAMAS_NANBOX_TAGS)        echo 1 ;;
        PYADAMAS_NO_BOUNDS)          echo 1 ;;   # 历史静默错值的开关：必须 miss
        PYADAMAS_NO_FPLIVE)          echo 1 ;;
        PYADAMAS_NO_RA)              echo 1 ;;
        PYADAMAS_RA_OPT)             echo 1 ;;
        PYADAMAS_RA_POOLCAP)         echo 2 ;;   # 数值
        PYADAMAS_STR_IADD)           echo 0 ;;   # -O2 起默认开
        PYADAMAS_TYPE_TAGS)          echo 0 ;;   # 默认 auto（本机 -O2 下有效为开）
        PYADAMAS_VECT)               echo 0 ;;   # 默认 on（任务给的示例）
        PYADAMAS_VECT_FASTFLOAT)     echo 1 ;;
        *)
            local v
            v=$(default_flip_value "${DEFVAL[$n]}")
            echo "cache_key_test: NOTE：$n 不在显式翻转表，按 default='${DEFVAL[$n]}' 推断翻转值 $v" >&2
            echo "$v"
            ;;
    esac
}

# 未登记开关的启发式：off/未设/auto/空 → 1（打开）；on → 0（关闭）；含数字 → 0。
default_flip_value() {
    local d=$1
    case "$d" in
        off*|未设*|未定义*|n-a|auto*|'') echo 1 ;;
        on*) echo 0 ;;
        *[0-9]*) echo 0 ;;
        *) echo 1 ;;
    esac
}

# 默认（快速）子集：覆盖「值模式 / 存在性模式 / 默认开→关 / 数值 / diagnostics-但改 asm」各形态。
DEFAULT_CASES=(
    'PYADAMAS_VECT=0'        # 值模式，默认开（任务示例）
    'PYADAMAS_NO_BOUNDS=1'   # 存在性模式；历史上静默错值的那次
    'PYADAMAS_AVX2=0'        # 默认开 → 关
    'PYADAMAS_LOOP_OPT=0'    # 数值掩码
    'PYADAMAS_ALIGN_CHECK=1' # diagnostic 但改 asm（P1 刚补进缓存键）
    'PYADAMAS_EXC_DIRECT=1'  # experimental 存在性开关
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

# ── 解析编译器路径 ──────────────────────────────────────────────
BIN=${BIN_ARG:-$ENV_BIN}
if [ -z "$BIN" ]; then
    for cand in "$ROOT/build/lead/pyadamas" "$ROOT/build/dev/pyadamas"; do
        if [ -x "$cand" ]; then BIN=$cand; break; fi
    done
fi
[ -n "$BIN" ] || die "找不到 pyadamas；用 --bin PATH 或 PYADAMAS_BIN 指定"
[ -x "$BIN" ] || die "编译器不存在或不可执行：$BIN"

# ── 自测：验证「缓存键漏项」一定会被本脚本判红 ──────────────────
run_selftest() {
    local st rc fail_n=0 pass_n=0
    st=$(mktemp -d "${TMPDIR:-/tmp}/pyadamas-cachekey-selftest.XXXXXX") || die "mktemp 失败"
    # 子脚本的 TMPDIR 指到 st 下：反例子跑会因失败保留临时目录，随 st 一起清掉，不污染 /tmp。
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

    # 反例：向 .def 副本追加一个「声明 cache=key、但编译器并不读」的开关。
    # 翻转它不会改变缓存身份（整程序缓存已关、模块清单也没它）→ 构建必然命中缓存，
    # 脚本必须判红并打印开关名 + 证据。这与「把某个开关从 toolchain_id() 里删掉」等价。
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

# ── 临时工作区与测试源 ──────────────────────────────────────────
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

# ── 单次构建 ────────────────────────────────────────────────────
# run_build <cache_dir> <输出> <日志> [VAR=VAL...]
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

# ── 失败取证 ────────────────────────────────────────────────────
case_fail() { # case_fail <标题> <日志> [说明]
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

# ── 单个开关的完整验证序列 ──────────────────────────────────────
run_case() {
    CUR_NAME=$1
    CUR_VALUE=$2
    local tag=${CUR_NAME#PYADAMAS_}
    CUR_CACHE="$TMP/cases/$tag/cache"
    local outdir="$TMP/cases/$tag/out"
    local base_bin="$outdir/base" flip_bin="$outdir/flip" revert_bin="$outdir/revert" rebase_bin="$outdir/rebase"
    local log rc
    mkdir -p "$CUR_CACHE" "$outdir"

    # ① 空缓存首编：必须重编
    log="$TMP/cases/$tag/01-baseline.log"
    run_build "$CUR_CACHE" "$base_bin" "$log"
    rc=$?
    if [ "$rc" -ne 0 ]; then case_fail "基线构建失败（rc=$rc）" "$log"; return; fi
    if ! saw_building "$log"; then
        case_fail "基线构建没有触发重编（缓存探测机制失效：缓存目录未隔离？）" "$log"; return
    fi

    # ② 同输入再编：必须命中
    log="$TMP/cases/$tag/02-warm.log"
    run_build "$CUR_CACHE" "$base_bin" "$log"
    rc=$?
    if [ "$rc" -ne 0 ]; then case_fail "基线第二次构建失败（rc=$rc）" "$log"; return; fi
    if ! saw_cached "$log"; then
        case_fail "基线第二次构建未命中缓存（缓存不稳定，本开关无法判定）" "$log"; return
    fi

    # ③ 翻转开关再编：核心断言 —— 必须 miss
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

    # ④ 去掉开关再编：必须成功，且产物与基线逐字节一致（行为回到基线）
    log="$TMP/cases/$tag/04-revert.log"
    run_build "$CUR_CACHE" "$revert_bin" "$log"
    rc=$?
    if [ "$rc" -ne 0 ]; then case_fail "去掉开关后编译失败（rc=$rc）" "$log"; return; fi
    if ! cmp -s "$base_bin" "$revert_bin"; then
        case_fail "去掉开关后产物与基线不一致（行为未回到基线）" "$log" \
            "逐字节比较：'$base_bin' vs '$revert_bin'"
        return
    fi

    # ⑤ 再编一遍：缓存必须重新对齐基线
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

# ── 用例选择 ────────────────────────────────────────────────────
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
