#!/usr/bin/env bash
# pyadamas 测试套件：正例 / 反例 / 运行 / 未建模 / 多模块 + 缓存。
# 用法：run_tests.sh <build-dir> <pyadamas-可执行文件>
#
# 敏捷模式：
#   PYADAMAS_TEST_FILTER='3[0-4]*' PYADAMAS_TEST_JOBS=8 bash tests/run_tests.sh build/dev build/dev/pyadamas
#   PYADAMAS_TEST_FILTER 按 basename 匹配（shell glob），只跑选中的用例。
#   PYADAMAS_TEST_JOBS 控制并行度，默认 nproc。
#
# 内存检查模式：
#   PYADAMAS_TEST_ASAN=1 bash tests/run_tests.sh build/dev build/dev/pyadamas
#   生成的程序带 AddressSanitizer 跑。RC/GC 类 bug 在 IR 层面看不出问题，
#   只有内存检查器能抓到「谁第一个读已释放内存」。
#   注意：只给**生成代码**插桩，编译器本身不插桩；整套闸门的耗时主要是
#   编译，所以墙钟与普通模式接近（465 个用例、8 作业实测约 2 分钟），
#   只有运行时间长的少数用例会明显变慢。
#   R22：rt_asan.o 已从默认构建移出；开 ASan 时本脚本会先按需补构建
#   （cmake --build <编译器构建目录> --target pyadamas_rt_asan）。
set -u

BUILD=${1:?build dir}
PYADAMAS=${2:?pyadamas binary}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT" || exit 1

JOBS=${PYADAMAS_TEST_JOBS:-$(nproc 2>/dev/null || echo 4)}
FILTER=${PYADAMAS_TEST_FILTER:-}
TEST_LIST=${PYADAMAS_TEST_LIST:-}   # 0.867：quick 闸门的 run 子集清单

# R22：ASan / 分配器调试版运行期（rt_asan.o / rt_allocdbg.o）已从默认 all 构建
# 移出（两变体约占 clean build 构建图 CPU 的 5.8%，见 docs/compile-speed.md §21），只在 --asan /
# PYADAMAS_CANARY / PYADAMAS_GUARD 时需要。这里按需补构建：构建目录取**编译器
# 二进制所在目录**——checkall 的 SUITE_BUILD_DIR 只是套件工作目录（默认
# build/gfix），二进制却来自 build/lead，rt_asan.o 的路径是在 configure 期写进
# build/lead/pyadamas 的，补错目录等于白建。
ensure_rt_variant() {
    local target=$1 obj=$2 why=$3 dir
    dir=$(cd "$(dirname "$PYADAMAS")" 2>/dev/null && pwd) || dir=""
    [ -n "$dir" ] && [ -f "$dir/CMakeCache.txt" ] || dir="$BUILD"
    # 注意：不能只看对象是否存在就返回——运行期源码变化后对象会过期（R22 实测
    # selfhost11 加了 pa_dyn_call_kw，旧 rt_asan.o 仍在 → 链接未定义符号）。
    # 总是走一次增量 cmake --build（已最新时是 no-op，毫秒级）。
    if ! command -v cmake >/dev/null 2>&1 || [ ! -f "$dir/CMakeCache.txt" ]; then
        printf '  [rt] 缺少 %s，且 %s 不是 CMake 构建目录，无法自动构建\n' "$obj" "$dir" >&2
        printf '       先执行: cmake --build <build-dir> --target %s\n' "$target" >&2
        return 1
    fi
    printf '  [rt] 按需构建 %s（%s）: %s -j%s\n' "$target" "$why" "$dir" "$JOBS" >&2
    cmake --build "$dir" --target "$target" -j"$JOBS" >&2 || return 1
    [ -f "$dir/$obj" ] && return 0
    printf '  [rt] 构建后仍缺 %s（目录 %s）\n' "$obj" "$dir" >&2
    return 1
}
VERIFY_ENV=""
ASAN=${PYADAMAS_TEST_ASAN:-0}
# IR 校验模式：每个用例编译时打开 PYADAMAS_VERIFY_IR，任何不变量违规都会
# 出现在 stderr 里（编译仍会成功）。用来在改 pass 之后确认没有把 IR 改坏。
# 基线是零违规，所以这里一旦有输出就是回归。
VERIFY=${PYADAMAS_TEST_VERIFY:-0}
# sanitizer 模式下的额外 build 参数与运行环境。
if [ "$ASAN" = 1 ]; then
    BUILD_FLAGS="--asan"
    # 默认关 leak 检测：GC 程序里「留到进程退出」的对象很多，会淹没真正的
    # use-after-free。要查泄漏时显式 ASAN_OPTIONS=detect_leaks=1。
    RUN_ENV="ASAN_OPTIONS=detect_leaks=0:halt_on_error=1"
else
    BUILD_FLAGS=""
    RUN_ENV=""
fi
# R22：需要调试版运行期的两个入口，按需补构建（失败直接退出：否则每个用例
# 都会以链接错误失败，刷屏且难看出根因）。
if [ "$ASAN" = 1 ]; then
    ensure_rt_variant pyadamas_rt_asan rt_asan.o "--asan 模式" || exit 2
else
    _canary=${PYADAMAS_CANARY:-}
    _guard=${PYADAMAS_GUARD:-}
    if { [ -n "$_canary" ] && [ "$_canary" != 0 ]; } || \
       { [ -n "$_guard" ] && [ "$_guard" != 0 ]; }; then
        ensure_rt_variant pyadamas_rt_debug rt_allocdbg.o "PYADAMAS_CANARY/GUARD" || exit 2
    fi
    unset _canary _guard
fi
if [ "$VERIFY" = 1 ]; then
    VERIFY_ENV="PYADAMAS_VERIFY_IR=1"
fi
# 优化档位（0.847）：PYADAMAS_TEST_OPT=3 时整批用例按 -O3 编译运行，
# 用来验证 O3 预设（ra/inline/borrow/str_iadd/loop 全开）的语义。
OPT_FLAGS=""
if [ -n "${PYADAMAS_TEST_OPT:-}" ]; then
    OPT_FLAGS="-O${PYADAMAS_TEST_OPT}"
fi
match() {
    [ -z "$FILTER" ] && return 0
    case "$(basename "$1")" in
        $FILTER) return 0 ;;
        *) return 1 ;;
    esac
}

# 0.867：quick 闸门的 run 子集（tests/gate/quick.list）。fail/strict/modules 不看这个文件。
match_quick() {
    match "$1" || return 1
    [ -z "$TEST_LIST" ] && return 0
    local base hit=1 pat
    base=$(basename "$1")
    while IFS= read -r pat; do
        case "$pat" in ''|'#'*) continue ;; esac
        case "$base" in $pat) hit=0; break ;; esac
    done < "$TEST_LIST"
    return $hit
}

# 依赖 OpenBLAS 的用例；库不存在时跳过而不是判失败。
HAVE_OPENBLAS=0
if find /usr/lib /lib -name 'libopenblas.so*' -print -quit 2>/dev/null | grep -q .; then
    HAVE_OPENBLAS=1
fi
need_blas() {
    case "$(basename "$1")" in
        99_cblas.py | 100_linalg.py) [ "$HAVE_OPENBLAS" = 1 ] ;;
        *) return 0 ;;
    esac
}

fail=0
prog="$BUILD/prog.tmp"
out="$BUILD/out.txt"
exp="$BUILD/exp.txt"

for f in tests/*.py; do
    match "$f" || continue
    name=$(basename "$f")
    printf '  %-28s ' "$name"
    if "$PYADAMAS" check "$f" > "$BUILD/check.txt" 2>&1; then
        head -1 "$BUILD/check.txt"
    else
        printf 'FAILED\n'
        sed -n '1,6p' "$BUILD/check.txt"
        fail=1
    fi
done

# 用例级编译开关（与 run_test 同口径）：fail/strict/unsupported 循环也认
# 文件头的 type-tags / lang-gaps / loop-opt 指令（门控负面用例需要）。
test_extra_env() {
    local extra=""
    if sed -n '1,8p' "$1" | grep -q '^# pyadamas: type-tags'; then
        extra="PYADAMAS_TYPE_TAGS=1"
    fi
    if sed -n '1,8p' "$1" | grep -q '^# pyadamas: lang-gaps'; then
        extra="PYADAMAS_LANG_GAPS=1"
    fi
    # 显式关门控（0.555：lang_gaps 现在按需自动开，要测「关掉时」的行为必须显式关）。
    if sed -n '1,8p' "$1" | grep -q '^# pyadamas: no-lang-gaps'; then
        extra="$extra PYADAMAS_LANG_GAPS=0"
    fi
    # 整数循环优化（仿射 BCE / 跳转线程化，默认关）：带这个指令的用例
    # 必须打开门控编译，否则门控里的错代码一次都跑不到。
    if sed -n '1,8p' "$1" | grep -q '^# pyadamas: loop-opt'; then
        extra="$extra PYADAMAS_LOOP_OPT=1"
    fi
    # R2b 边界消除扩展（默认关）：任意系数仿射下标 / float kind4 守卫合并的
    # 语义用例必须带门控编译，否则跑的是旧路径，克隆循环一次都覆盖不到。
    if sed -n '1,8p' "$1" | grep -q '^# pyadamas: bce'; then
        extra="$extra PYADAMAS_BCE=1"
    fi
    # 特化 SIMD（0.384 起默认关，只作对照）：守向量化路径的用例必须显式开，
    # 否则测的是标量 fallback，路径里的错代码一次都跑不到。
    if sed -n '1,8p' "$1" | grep -q '^# pyadamas: simd'; then
        extra="$extra PYADAMAS_SIMD=1"
    fi
    # 通用向量化（0.384 起默认开）：负例/边界用例显式开，别让默认值变化把
    # 它们悄悄降级成标量测试。
    if sed -n '1,8p' "$1" | grep -q '^# pyadamas: vect'; then
        extra="$extra PYADAMAS_VECT=1"
    fi
    # 方案 A 第二步（raise 直接跳 LP，默认关）：语义对拍用例必须开这个门控，
    # 否则跑的是老路径，直接跳分支一次都覆盖不到。
    if sed -n '1,8p' "$1" | grep -q '^# pyadamas: exc-direct'; then
        extra="$extra PYADAMAS_EXC_DIRECT=1"
    fi
    # 虚调用去虚拟化（默认关）：语义钉子/跨模块护栏用例必须带门控编译，
    # 否则测的是老路径，pass 里改坏 IR 一次都跑不到。
    if sed -n '1,8p' "$1" | grep -q '^# pyadamas: vdevirt'; then
        extra="$extra PYADAMAS_DEVIRT_VCALL=1"
    fi
    # 多实现 VCall 的 2 路守卫直调（默认关，P8）：语义钉子必须带门控编译，
    # 否则跑的是原 vcall，守卫命中/回退两条路径一次都覆盖不到。
    if sed -n '1,8p' "$1" | grep -q '^# pyadamas: devirt-guard'; then
        extra="$extra PYADAMAS_DEVIRT_GUARD=1"
    fi
    # 容器访问全内联（R2，默认关）：call.rt pa_list_get/set 内联路径的语义
    # 用例必须带门控编译，否则跑的是运行时调用，内联序列一次都覆盖不到。
    if sed -n '1,8p' "$1" | grep -q '^# pyadamas: inline-list'; then
        extra="$extra PYADAMAS_INLINE_LIST=1"
    fi
    # B2 list 后缀原地收缩（0.846，-O3 默认开）：形态用例必须带门控编译。
    if sed -n '1,8p' "$1" | grep -q '^# pyadamas: list-suffix'; then
        extra="$extra PYADAMAS_LIST_SUFFIX=1"
    fi
    # 只读借用细化（PYADAMAS_BORROW_OPT，默认 0 关 / -O3 开）：借用语义用例
    # 必须显式开门控（套件默认 -O2），否则跑的是未优化的旧路径。
    if sed -n '1,8p' "$1" | grep -q '^# pyadamas: borrow'; then
        extra="$extra PYADAMAS_BORROW_OPT=1"
    fi
    # P2 隔离模式（0.860）：跨 M 只允许标量/int channel 的语义用例。
    if sed -n '1,8p' "$1" | grep -q '^# pyadamas: vt-isolate'; then
        extra="$extra PYADAMAS_VT_ISOLATE=1"
    fi
    if sed -n '1,8p' "$1" | grep -q '^# pyadamas: strict-contract'; then
        extra="$extra PYADAMAS_STRICT_CONTRACT=1 PYADAMAS_STRICT_CONTRACT_ENTRY=1"
    fi
    printf '%s' "$extra"
}

for f in tests/fail/*.py; do
    match "$f" || continue
    name=$(basename "$f")
    want=$(head -1 "$f" | sed -n 's/^# expect: //p')
    got=$(env $(test_extra_env "$f") "$PYADAMAS" check "$f" 2>&1 >/dev/null | head -1)
    printf '  %-28s ' "$name"
    if [ -z "$got" ]; then
        printf 'MISSED (expected: %s)\n' "$want"
        fail=1
    elif ! printf '%s' "$got" | grep -qF "$want"; then
        printf 'WRONG: %s\n' "$got"
        fail=1
    else
        printf 'rejected (%s)\n' "$want"
    fi
done

# ── 运行用例：并行编译 + 运行，结果按文件名顺序汇总 ──────────────
logdir="$BUILD/testlogs.$$"
rm -rf "$logdir"
mkdir -p "$logdir"

run_test() {
    local f=$1 name res extra
    name=$(basename "$f")
    res="$logdir/$name.res"
    local p="$logdir/$name.prog" o="$logdir/$name.out" e="$logdir/$name.exp"
    # 用例级编译开关：文件头出现「# pyadamas: type-tags」时以
    # PYADAMAS_TYPE_TAGS=1 编译运行（P2 运行期类型标签，默认关；这些用例
    # 的正确输出依赖标签，关着跑必然 OUTPUT DIFF）。
    extra=""
    if sed -n '1,8p' "$f" | grep -q '^# pyadamas: type-tags'; then
        extra="PYADAMAS_TYPE_TAGS=1"
    fi
    # P4 语言缺口（lang-gaps）：异常类当值/file 协议/traceback/dataclass。
    # 驱动侧 LANG_GAPS=1 会强制带上 TYPE_TAGS（CLASS tag 是表示基础）。
    if sed -n '1,8p' "$f" | grep -q '^# pyadamas: lang-gaps'; then
        extra="PYADAMAS_LANG_GAPS=1"
    fi
    # 整数循环优化（loop-opt，默认关）：仿射 BCE 的回归用例必须带门控编译。
    if sed -n '1,8p' "$f" | grep -q '^# pyadamas: loop-opt'; then
        extra="$extra PYADAMAS_LOOP_OPT=1"
    fi
    # R2b 边界消除扩展（默认关）：语义用例带门控编译。
    if sed -n '1,8p' "$f" | grep -q '^# pyadamas: bce'; then
        extra="$extra PYADAMAS_BCE=1"
    fi
    # 虚调用去虚拟化（默认关，vdevirt.py 等语义钉子必须开）。
    if sed -n '1,8p' "$f" | grep -q '^# pyadamas: vdevirt'; then
        extra="$extra PYADAMAS_DEVIRT_VCALL=1"
    fi
    # 多实现 VCall 的 2 路守卫直调（默认关，P8）。
    if sed -n '1,8p' "$f" | grep -q '^# pyadamas: devirt-guard'; then
        extra="$extra PYADAMAS_DEVIRT_GUARD=1"
    fi
    # 容器访问全内联（R2，默认关，inline_list_smoke.py 必须开）。
    if sed -n '1,8p' "$f" | grep -q '^# pyadamas: inline-list'; then
        extra="$extra PYADAMAS_INLINE_LIST=1"
    fi
    # 0.846/0.860：门控用例（list 后缀收缩 / P2 隔离模式）。
    if sed -n '1,8p' "$f" | grep -q '^# pyadamas: list-suffix'; then
        extra="$extra PYADAMAS_LIST_SUFFIX=1"
    fi
    # 只读借用细化（默认 0 关 / -O3 开）：借用语义用例显式开门控。
    if sed -n '1,8p' "$f" | grep -q '^# pyadamas: borrow'; then
        extra="$extra PYADAMAS_BORROW_OPT=1"
    fi
    if sed -n '1,8p' "$f" | grep -q '^# pyadamas: vt-isolate'; then
        extra="$extra PYADAMAS_VT_ISOLATE=1"
    fi
    if sed -n '1,8p' "$f" | grep -q '^# pyadamas: strict-contract'; then
        extra="$extra PYADAMAS_STRICT_CONTRACT=1"
    fi
    # 输出加大小上限：用例卡进死循环时它会一直写，曾经留下 19G 的单个
    # 日志文件（78_enumerate_zip.py.out），把 build 目录撑到 32G。
    # 截断后 diff 必然不等，用例照样报 OUTPUT DIFF，不影响判定。
    # run 子命令会 fork 出编译产物再执行；sanitizer 选项要靠环境变量传给
    # 那个子进程，所以套一层 env。
    if ! env $RUN_ENV $extra $VERIFY_ENV "$PYADAMAS" $BUILD_FLAGS run $OPT_FLAGS --rebuild -o "$p" "$f" 2>&1 | head -c 1048576 > "$o"; then
        { echo FAILED; sed -n '1,6p' "$o"; } > "$res"
        return
    fi
    sed -n '/^# --- expect ---$/,$p' "$f" | tail -n +2 | sed -E 's/^# ?//' > "$e"
    if diff -q "$e" "$o" > /dev/null 2>&1; then
        echo "ran ok" > "$res"
    else
        { echo "OUTPUT DIFF"; diff "$e" "$o" | head -12; } > "$res"
    fi
}

# 兜底清理：异常退出（Ctrl-C、崩溃）时也要把日志目录删掉，否则
# build/ 下会堆积 testlogs.<pid> 目录。
cleanup_logs() { rm -rf "$logdir"; }
trap cleanup_logs EXIT INT TERM

for f in tests/run/*.py; do
    match_quick "$f" || continue
    need_blas "$f" || continue
    ( run_test "$f" ) &
    while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do
        wait -n || true
    done
done
wait

for f in tests/run/*.py; do
    match_quick "$f" || continue
    name=$(basename "$f")
    printf '  %-28s ' "$name"
    if ! need_blas "$f"; then
        printf 'skipped (no OpenBLAS)\n'
        continue
    fi
    res="$logdir/$name.res"
    if [ -f "$res" ]; then
        first=$(head -1 "$res")
        printf '%s\n' "$first"
        tail -n +2 "$res"
        [ "$first" = "ran ok" ] || fail=1
    else
        printf 'MISSING RESULT\n'
        fail=1
    fi
done

for f in tests/unsupported/*.py; do
    match "$f" || continue
    name=$(basename "$f")
    want=$(head -1 "$f" | sed -n 's/^# unsupported: //p')
    got=$(env $(test_extra_env "$f") "$PYADAMAS" check -v "$f" 2>&1 >/dev/null | head -1)
    printf '  %-28s ' "$name"
    if ! printf '%s' "$got" | grep -qF "$want"; then
        printf 'NOT MARKED (expected: %s)\n' "$want"
        fail=1
    elif env $(test_extra_env "$f") "$PYADAMAS" build -o "$prog" "$f" > /dev/null 2>&1; then
        printf 'COMPILED ANYWAY\n'
        fail=1
    else
        printf 'parsed, refused by backend\n'
    fi
done

# ── 必须拒绝（错误在降级/构建期才出现，check 看不到）────────────
for f in tests/strict/*.py; do
    [ -e "$f" ] || continue
    match "$f" || continue
    name=$(basename "$f")
    want=$(head -1 "$f" | sed -n 's/^# expect: //p')
    # 0.951（评估 P0）：**空 expect 必须判失败**。
    #
    # 原来取不到 `# expect:` 就是空串，而 `grep -qF ""` 恒真 ⇒ 只要编译器
    # 报**任何**错误就 PASS。实测 tests/strict 里有 6 个反例首行是普通注释
    # 而不是 `# expect:`，于是「类实例→float 必须报错」这类 P0 反例，
    # 改成静默接受也会绿 —— 闸门在说谎。
    if [ -z "$want" ]; then
        printf '  %-28s NO-EXPECT\n' "$name"
        fail=1
        continue
    fi
    printf '  %-28s ' "$name"
    got=$(env $(test_extra_env "$f") "$PYADAMAS" build -o "$prog" "$f" 2>&1 >/dev/null | head -1)
    if [ -z "$got" ]; then
        printf 'COMPILED (expected refusal: %s)\n' "$want"
        fail=1
    elif ! printf '%s' "$got" | grep -qF "$want"; then
        printf 'WRONG: %s\n' "$got"
        fail=1
    else
        printf 'rejected (%s)\n' "$want"
    fi
done

# ── 多模块：并行（各自独立目录，缓存互不影响）──────────────────
modlog="$BUILD/modlogs.$$"
rm -rf "$modlog"
mkdir -p "$modlog"

run_module() {
    local d=$1 name res
    name=$(basename "$d")
    res="$modlog/$name.res"
    local p="$modlog/$name.prog" o="$modlog/$name.out" e="$modlog/$name.exp" err="$modlog/$name.err"
    if ! env $(test_extra_env "$d/main.py") "$PYADAMAS" run --rebuild -o "$p" "$d/main.py" > "$o" 2>&1; then
        { echo FAILED; sed -n '1,8p' "$o"; } > "$res"
        return
    fi
    sed -n '/^# --- expect ---$/,$p' "$d/main.py" | tail -n +2 | sed -E 's/^# ?//' > "$e"
    if ! diff -q "$e" "$o" > /dev/null 2>&1; then
        { echo "OUTPUT DIFF"; diff "$e" "$o" | head -12; } > "$res"
        return
    fi
    if ! env $(test_extra_env "$d/main.py") "$PYADAMAS" run -v -o "$p" "$d/main.py" > /dev/null 2> "$err"; then
        echo "SECOND RUN FAILED" > "$res"
        return
    fi
    if ! grep -q "cached module" "$err"; then
        echo "CACHE MISS" > "$res"
        return
    fi
    if ! env $(test_extra_env "$d/main.py") "$PYADAMAS" check --imports "$d/main.py" > "$modlog/$name.chk" 2>&1; then
        { echo "CHECK --imports FAILED"; sed -n '1,6p' "$modlog/$name.chk"; } > "$res"
        return
    fi
    echo "ran ok" > "$res"
}

for d in tests/modules/*/; do
    match "${d}main.py" || continue
    ( run_module "$d" ) &
    while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do
        wait -n || true
    done
done
wait

for d in tests/modules/*/; do
    match "${d}main.py" || continue
    name=$(basename "$d")
    res="$modlog/$name.res"
    printf '  %-28s ' "module:$name"
    if [ -f "$res" ]; then
        first=$(head -1 "$res")
        printf '%s\n' "$first"
        tail -n +2 "$res"
        [ "$first" = "ran ok" ] || fail=1
    else
        printf 'MISSING RESULT\n'
        fail=1
    fi
done

# ── 缓存键正确性（全是「静默错误结果」类回归）──────────────────
#
# 守五件事：
#   * 切 --target 必须重编（否则拿另一个 ABI 的 mod.o 链接）；
#   * 老格式清单必须判失效（不能把 v1 当 v2 读，字段缺失 → 误命中）；
#   * toolchain 指纹失效必须生效（换编译器不能复用旧产物），且可覆盖/可命中；
#   * **源路径必须进模块缓存键**（R32 修）：mod.o 内嵌 `__file__` 全局与调试
#     信息 `.Ldbfile`/`.file`/`.loc` 的源文件绝对路径，同内容拷到另一目录后
#     必须重编（旧行为：命中首份产物 → 程序打印旧路径，静默错值）；
#   * 接口 `mod.pya` 的编码**不含路径**（诊断信息用解码端路径兜底），所以同
#     内容模块的接口必须逐字节相同、interface_hash 不随绝对路径变。
if match "cache:key"; then
    ck="$BUILD/cachekey"
    rm -rf "$ck"
    mkdir -p "$ck"
    cp -R tests/modules/chain "$ck/proj"
    cstore="$ck/store"
    ck_fail=0
    ck_run() { env PYADAMAS_CACHE_DIR="$cstore" "$PYADAMAS" "$@"; }
    printf '  %-28s ' "cache:key"
    # 1) 基线：首次构建成功，第二次必须命中缓存。
    if ! ck_run build -o "$ck/p1" "$ck/proj/main.py" > "$ck/b1.log" 2>&1; then
        echo "FAILED (first build)"; sed -n '1,6p' "$ck/b1.log"; ck_fail=1
    elif ! ck_run build -v -o "$ck/p1" "$ck/proj/main.py" 2> "$ck/b2.err"; then
        echo "FAILED (second build)"; sed -n '1,6p' "$ck/b2.err"; ck_fail=1
    elif ! grep -q 'cached module' "$ck/b2.err"; then
        echo "FAILED (second build did not hit cache)"; ck_fail=1
    fi
    # 2) 切目标 ABI 必须重编。win64 在本机只做交叉汇编验证，最终汇编/链接
    #    可能失败 —— 这里只看「有没有重新编译」，不看退出码。
    if [ "$ck_fail" = 0 ]; then
        ck_run build -v --target=x86_64-win64 -o "$ck/p2" "$ck/proj/main.py" 2> "$ck/b3.err" || true
        if ! grep -q 'building module' "$ck/b3.err"; then
            echo "FAILED (--target switch reused another ABI's cache)"; ck_fail=1
        fi
    fi
    # 3) 老格式清单（上一代 pyadamasmanifest 2）必须判失效。
    #    清单代数随格式改动递增：v2 = 上一版（target 有、modulever 无）。
    if [ "$ck_fail" = 0 ]; then
        ck_run build -o "$ck/p1" "$ck/proj/main.py" > /dev/null 2>&1 || true
        oldm=$(find "$cstore" -name manifest | head -1)
        if [ -n "$oldm" ]; then
            sed -i 's/^pyadamasmanifest 3$/pyadamasmanifest 2/' "$oldm"
            ck_run build -v -o "$ck/p1" "$ck/proj/main.py" 2> "$ck/b4.err" || true
            if ! grep -q 'building module' "$ck/b4.err"; then
                echo "FAILED (old manifest format accepted as new)"; ck_fail=1
            fi
        else
            echo "FAILED (no manifest written)"; ck_fail=1
        fi
    fi
    # 4) toolchain 覆盖口：换 id 必须失效；同 id 必须命中。
    if [ "$ck_fail" = 0 ]; then
        env PYADAMAS_CACHE_DIR="$cstore" PYADAMAS_TOOLCHAIN_ID=alt \
            "$PYADAMAS" build -v -o "$ck/p1" "$ck/proj/main.py" 2> "$ck/b5.err" || true
        if ! grep -q 'building module' "$ck/b5.err"; then
            echo "FAILED (toolchain change reused cache)"; ck_fail=1
        fi
    fi
    if [ "$ck_fail" = 0 ]; then
        env PYADAMAS_CACHE_DIR="$cstore" PYADAMAS_TOOLCHAIN_ID=alt \
            "$PYADAMAS" build -v -o "$ck/p1" "$ck/proj/main.py" 2> "$ck/b6.err" || true
        if ! grep -q 'cached module' "$ck/b6.err"; then
            echo "FAILED (same toolchain id did not hit cache)"; ck_fail=1
        fi
    fi
    # 5) 源路径进模块缓存键（R32）：同一份源码拷到另一目录，mod.o 内嵌的
    #    __file__/调试路径不同 ⇒ 必须重编，不能命中；接口不含路径 ⇒ mod.pya
    #    必须逐字节相同（interface_hash 与绝对路径无关）。
    if [ "$ck_fail" = 0 ]; then
        # 步骤 4 把清单刷成了 alt 指纹；先恢复一次正常指纹的清单再比。
        ck_run build -o "$ck/p1" "$ck/proj/main.py" > /dev/null 2>&1 || ck_fail=1
        find "$cstore" -name mod.pya -exec md5sum {} + 2>/dev/null | awk '{print $1}' | sort -u > "$ck/pya1"
        cp -R "$ck/proj" "$ck/proj2"
        ck_run build -v -o "$ck/p3" "$ck/proj2/main.py" 2> "$ck/b7.err" || ck_fail=1
        if [ "$ck_fail" = 0 ] && ! grep -q 'building module' "$ck/b7.err"; then
            echo "FAILED (copy to another dir hit cache -> module key lacks source path)"; ck_fail=1
        fi
        if [ "$ck_fail" = 0 ]; then
            find "$cstore" -name mod.pya -exec md5sum {} + 2>/dev/null | awk '{print $1}' | sort -u > "$ck/pya2"
            if [ -n "$(comm -23 "$ck/pya1" "$ck/pya2")" ]; then
                echo "FAILED (interface hash depends on absolute path)"; ck_fail=1
            fi
        fi
        if [ "$ck_fail" = 0 ]; then
            # 换目录重编后的程序输出必须与首份一致（不是靠命中旧产物）。
            out1=$("$ck/p1" 2>&1)
            out3=$("$ck/p3" 2>&1)
            if [ "$out1" != "$out3" ]; then
                echo "FAILED (copied project output differs after path-keyed rebuild)"; ck_fail=1
            fi
        fi
    fi
    rm -rf "$ck"
    [ "$ck_fail" = 0 ] && echo "ran ok" || fail=1
fi

# ── 数据平面：deps --json 模块图（构建系统/PM/IDE 的稳定接口）──────
#
# 守：确定性（两次逐字节相同）、无绝对路径/时间戳、关键字段齐全、
#     mangling 带版本段（P0 版本进符号的编码路径）。
if match "deps:json"; then
    dj="$BUILD/depsjson"
    rm -rf "$dj"
    mkdir -p "$dj"
    cp -R tests/modules/chain "$dj/proj"
    dstore="$dj/cache"
    dj_fail=0
    dj_run() { env PYADAMAS_CACHE_DIR="$dstore" "$PYADAMAS" deps --json "$@"; }
    printf '  %-28s ' "deps:json"
    if ! dj_run "$dj/proj/main.py" > "$dj/a.json" 2> "$dj/a.err"; then
        echo "FAILED (deps exit)"; sed -n '1,6p' "$dj/a.err"; dj_fail=1
    fi
    if [ "$dj_fail" = 0 ]; then
        dj_run "$dj/proj/main.py" > "$dj/b.json" 2>/dev/null || dj_fail=1
        cmp -s "$dj/a.json" "$dj/b.json" || { echo "FAILED (not deterministic)"; dj_fail=1; }
    fi
    if [ "$dj_fail" = 0 ]; then
        for pat in '"kind": "pyadamas-deps"' '"module_format":' '"module_version":' '"mangled":' \
                   '"interface_hash":' '"deps":' '"entry": true' '"version": "0"'; do
            if ! grep -qF "$pat" "$dj/a.json"; then
                echo "FAILED (missing $pat)"; dj_fail=1; break
            fi
        done
    fi
    if [ "$dj_fail" = 0 ] && grep -qE '"(path|root)": "/' "$dj/a.json"; then
        echo "FAILED (absolute path in JSON)"; dj_fail=1
    fi
    if [ "$dj_fail" = 0 ] && grep -qE '20[0-9]{2}-[0-9]{2}-[0-9]{2}' "$dj/a.json"; then
        echo "FAILED (timestamp in JSON)"; dj_fail=1
    fi
    # 版本段进 mangling：默认 $v$0；覆盖版本后必须变成 $v$7。
    if [ "$dj_fail" = 0 ] && ! grep -qF '$v$0' "$dj/a.json"; then
        echo "FAILED (default version segment missing in mangled)"; dj_fail=1
    fi
    if [ "$dj_fail" = 0 ]; then
        if env PYADAMAS_CACHE_DIR="$dstore" PYADAMAS_MODULE_VERSION=7 \
               "$PYADAMAS" deps --json "$dj/proj/main.py" > "$dj/v7.json" 2>/dev/null; then
            grep -qF '$v$7' "$dj/v7.json" || { echo "FAILED (version not in mangled)"; dj_fail=1; }
        else
            echo "FAILED (version overridden deps)"; dj_fail=1
        fi
    fi
    # --out= 与 stdout 必须等价
    if [ "$dj_fail" = 0 ]; then
        if dj_run --out="$dj/out.json" "$dj/proj/main.py" > /dev/null 2>&1; then
            cmp -s "$dj/out.json" "$dj/a.json" || { echo "FAILED (--out differs)"; dj_fail=1; }
        else
            echo "FAILED (--out)"; dj_fail=1
        fi
    fi
    rm -rf "$dj"
    [ "$dj_fail" = 0 ] && echo "ran ok" || fail=1
fi

# ── 数据平面：build --module-map（显式模块映射）────────────────────
#
# 守：deps 产物能直接喂回 build（往返一致）、改映射路径必须改变解析结果、
#     映射指向不存在的文件必须明确报错、旧 manifest 格式必须判失效。
if match "modulemap"; then
    mm="$BUILD/modulemap"
    rm -rf "$mm"
    mkdir -p "$mm/proj"
    mstore="$mm/cache"
    mm_fail=0
    mm_run() { env PYADAMAS_CACHE_DIR="$mstore" "$PYADAMAS" "$@"; }
    printf '  %-28s ' "modulemap"
    printf 'def f() -> int:\n    return 100\n' > "$mm/proj/a.py"
    printf 'def f() -> int:\n    return 200\n' > "$mm/proj/a2.py"
    printf 'import a\n\nprint(a.f())\n' > "$mm/proj/main.py"
    mmap="$mm/proj/pyadamas.map"
    # 1) 往返：deps --out 生成 map，build 用它复原同一构建
    if ! mm_run deps --json --out="$mmap" "$mm/proj/main.py" > "$mm/deps.log" 2>&1; then
        echo "FAILED (deps --out)"; sed -n '1,5p' "$mm/deps.log"; mm_fail=1
    elif ! mm_run build --module-map="$mmap" -o "$mm/p1" "$mm/proj/main.py" > "$mm/b1.log" 2>&1; then
        echo "FAILED (build with map)"; sed -n '1,6p' "$mm/b1.log"; mm_fail=1
    elif [ "$("$mm/p1")" != "100" ]; then
        echo "FAILED (round-trip output)"; mm_fail=1
    fi
    # 2) 改映射里的路径必须改变解析结果
    if [ "$mm_fail" = 0 ]; then
        sed -i 's/"a.py"/"a2.py"/' "$mmap"
        if ! mm_run build --module-map="$mmap" -o "$mm/p2" "$mm/proj/main.py" > "$mm/b2.log" 2>&1; then
            echo "FAILED (build with edited map)"; sed -n '1,6p' "$mm/b2.log"; mm_fail=1
        elif [ "$("$mm/p2")" != "200" ]; then
            echo "FAILED (map did not change resolution)"; mm_fail=1
        fi
    fi
    # 3) 映射指向不存在的文件 → 非零退出 + 明确报错
    if [ "$mm_fail" = 0 ]; then
        sed -i 's/"a2.py"/"nope.py"/' "$mmap"
        if mm_run build --module-map="$mmap" -o "$mm/p3" "$mm/proj/main.py" > "$mm/b3.log" 2>&1; then
            echo "FAILED (missing mapped file accepted)"; mm_fail=1
        elif ! grep -q "points to missing file" "$mm/b3.log"; then
            echo "FAILED (unclear missing-file error)"; mm_fail=1
        fi
        sed -i 's/"nope.py"/"a.py"/' "$mmap"
    fi
    # 4) 缓存键含版本段：换 PYADAMAS_MODULE_VERSION 必须重编
    if [ "$mm_fail" = 0 ]; then
        if ! env PYADAMAS_CACHE_DIR="$mstore" PYADAMAS_MODULE_VERSION=7 \
                "$PYADAMAS" build -v -o "$mm/p4" "$mm/proj/main.py" 2> "$mm/b4.err"; then
            echo "FAILED (version-override build)"; mm_fail=1
        elif ! grep -q 'building module' "$mm/b4.err"; then
            echo "FAILED (version change reused cache)"; mm_fail=1
        fi
    fi
    # 5) 旧清单（pyadamasmanifest 2）必须判失效
    if [ "$mm_fail" = 0 ]; then
        # 步骤 4 用版本 7 写过另一批缓存目录（键含版本）；先清掉，否则
        # find 可能挑到那批不参与本次构建的 manifest，测了个寂寞。
        rm -rf "$mstore"/*-v7-*
        # --rebuild 让本次构建用到的 manifest 全是新写的；再挑**最新**那份，
        # 避免挑到另一份同名模块（步骤 2 用过 a2.py）的旧缓存目录。
        mm_run build --rebuild -o "$mm/p1" "$mm/proj/main.py" > /dev/null 2>&1 || mm_fail=1
        mf=$(find "$mstore" -name manifest -printf '%T@ %p\n' 2>/dev/null | sort -n | tail -1 | cut -d' ' -f2-)
        if [ -n "$mf" ]; then
            sed -i 's/^pyadamasmanifest 3$/pyadamasmanifest 2/' "$mf"
            mm_run build -v -o "$mm/p1" "$mm/proj/main.py" 2> "$mm/b5.err" || mm_fail=1
            grep -q 'building module' "$mm/b5.err" || { echo "FAILED (old manifest accepted)"; sed -n '1,5p' "$mm/b5.err"; mm_fail=1; }
        else
            echo "FAILED (no manifest)"; mm_fail=1
        fi
    fi
    rm -rf "$mm"
    [ "$mm_fail" = 0 ] && echo "ran ok" || fail=1
fi

# ── cdecl：头文件 → .cpya ──────────────────────────────────────
if match "cdecl"; then
    cdir="$BUILD/cdecl"
    rm -rf "$cdir"
    mkdir -p "$cdir"
    printf '  %-28s ' "cdecl:sample"
    if ! "$PYADAMAS" cdecl tests/cdecl/sample.h -o "$cdir/sample.cpya" \
            --link "tests/cdecl/sample.c" \
            --link "tests/cdecl/sample_extra.c" > "$cdir/gen.out" 2>&1; then
        printf 'GENERATE FAILED\n'
        sed -n '1,6p' "$cdir/gen.out"
        fail=1
    else
        sed -n '/^# --- expect ---$/,$p' tests/cdecl/main.py | tail -n +2 | \
            sed -E 's/^# ?//' > "$cdir/exp"
        if ! "$PYADAMAS" run --rebuild -I "$cdir" -o "$cdir/prog" \
                tests/cdecl/main.py > "$cdir/out" 2>&1; then
            printf 'RUN FAILED\n'
            sed -n '1,6p' "$cdir/out"
            fail=1
        elif diff -q "$cdir/exp" "$cdir/out" > /dev/null 2>&1; then
            printf 'ran ok\n'
        else
            printf 'OUTPUT DIFF\n'
            diff "$cdir/exp" "$cdir/out" | head -12
            fail=1
        fi
    fi
fi

# ── CFI：生成代码的栈展开规则 ─────────────────────────────────
#
# 探针用 libgcc 的 _Unwind_Backtrace 走一遍当前栈：它只认 .eh_frame，
# 不看 prologue、也不跟 rbp 链。生成代码的 CFI 一旦断了，深度会立刻
# 掉回 2（只数到第一个生成帧），比任何结构性检查都直接。
if match "cfi"; then
    fidir="$BUILD/cfi"
    rm -rf "$fidir"
    mkdir -p "$fidir"
    printf '  %-28s ' "cfi:unwind"
    if ! "$PYADAMAS" cdecl tests/cfi/probe.h -o "$fidir/probe.cpya" \
            --link "tests/cfi/probe.c" > "$fidir/gen.out" 2>&1; then
        printf 'GENERATE FAILED\n'
        sed -n '1,6p' "$fidir/gen.out"
        fail=1
    else
        sed -n '/^# --- expect ---$/,$p' tests/cfi/main.py | tail -n +2 | \
            sed -E 's/^# ?//' > "$fidir/exp"
        if ! "$PYADAMAS" run --rebuild -I "$fidir" -o "$fidir/prog" \
                tests/cfi/main.py > "$fidir/out" 2>&1; then
            printf 'RUN FAILED\n'
            sed -n '1,6p' "$fidir/out"
            fail=1
        elif diff -q "$fidir/exp" "$fidir/out" > /dev/null 2>&1; then
            printf 'ran ok\n'
        else
            printf 'OUTPUT DIFF\n'
            diff "$fidir/exp" "$fidir/out" | head -12
            fail=1
        fi
    fi
fi

rm -rf "$logdir" "$modlog"
rm -f "$prog" "$out" "$exp" "$BUILD/check.txt"
exit "$fail"
