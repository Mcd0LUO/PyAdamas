#!/bin/bash
# tests/exc/z1_rt/run.sh -- one command to verify the 'hand-written asm + personality + LSDA' end-to-end pipeline (Z1.5)
#
#   Usage: bash tests/exc/z1_rt/run.sh
#   Exit code: 0 = all pass; 1 = failures
#
# Verified content (all compiled directly with gcc/g++, without the repository CMake build):
#   1. runtime/rt_personality.c compiles strictly with -O2 -Wall -Wextra -Werror -I runtime;
#   2. 6 hand-written assembly fixtures + driver compile and link into test programs;
#   3. all driver assertions pass under both -no-pie and PIE linking:
#      step 1 (plumbing without LSDA + 0x1b personality direct call),
#      step 2 (GCC-style 20-byte LSDA: ttype=0x9b + null entry + filter=1 catch-all),
#      negative A (illegal TType encoding), negative B (call-site table out of range),
#      CONTINUE selection for filter<0 (exception spec),
#      FORCE_UNWIND does not call _Unwind_SetIP,
#      step 3 (two-phase unwind order, landing-pad-less frames skipped, _Unwind_Resume);
#   4. cross-check: the same z1_step2.S assembled with -Wa,--defsym,Z1_CROSSCHECK=1 makes a
#      'region has only a C++ throw' variant, with the personality slot replaced by the real
#      __gxx_personality_v0, observed by a C++ outer try/catch(int) -- the fixture frame must be
#      treated as catch-all (LP runs once, exception swallowed, caught=0), for both link modes.
#
# Requires: Linux x86-64, gcc/g++, binutils (readelf), libstdc++/libgcc_s.
# Build artifacts go to a temp dir and are removed on exit.

set -u

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
CC=${CC:-gcc}
CXX=${CXX:-g++}
BUILD=$(mktemp -d "${TMPDIR:-/tmp}/z1_rt.XXXXXX") || { echo "mktemp 失败"; exit 1; }
trap 'rm -rf "$BUILD"' EXIT

FAILS=0
CHECKS=0
FIXTURES="z1_step1 z1_step2 z1_step3 z1_broken_lsda z1_broken_table z1_spec_lsda"

ok()  { printf '[PASS] %s\n' "$*"; }
bad() { printf '[FAIL] %s\n' "$*"; FAILS=$((FAILS + 1)); }

echo "==== z1_rt（Z1.5：ABI 语义 + GCC 同款 LSDA）===="
echo "仓库根：$ROOT"
echo "构建目录：$BUILD"
echo

# -- 1) acceptance condition: rt_personality.c compiles strictly (will enter rt.o directly later) --
if "$CC" -O2 -Wall -Wextra -Werror -I "$ROOT/runtime" \
        -c "$ROOT/runtime/rt_personality.c" -o "$BUILD/rt_personality_strict.o"; then
    ok "rt_personality.c 严格编译（-O2 -Wall -Wextra -Werror -I runtime）"
else
    bad "rt_personality.c 严格编译失败"
fi

# -- 2) test programs: build_suite <dir> <CFLAGS suffix> <link args> --
build_suite() {
    local dir=$1 cflags=$2 lflags=$3
    mkdir -p "$dir" || return 1
    "$CC" $cflags -DPA_PERSONALITY_TRACE -I "$ROOT/runtime" \
        -c "$ROOT/runtime/rt_personality.c" -o "$dir/rt_personality.o" || return 1
    "$CC" $cflags -DPA_PERSONALITY_TRACE -c "$HERE/driver.c" -o "$dir/driver.o" || return 1
    "$CC" $cflags -c "$HERE/stub_personality.c" -o "$dir/stub_personality.o" || return 1
    local f objlist=""
    for f in $FIXTURES; do
        "$CC" -c "$HERE/$f.S" -o "$dir/$f.o" || return 1
        objlist="$objlist $dir/$f.o"
    done
    "$CC" $lflags -o "$dir/z1_rt" "$dir/driver.o" "$dir/stub_personality.o" \
        "$dir/rt_personality.o" $objlist || return 1
}

# run_suite <dir> <label>: run the driver, assert all pass, print driver PASS/SUMMARY
run_suite() {
    local dir=$1 label=$2
    if ! timeout -s KILL 30 "$dir/z1_rt" > "$dir/out.txt" 2> "$dir/err.txt"; then
        bad "$label：测试程序退出码非 0"
        sed 's/^/    /' "$dir/err.txt" | head -20
        grep '^PASS: \|^FAIL: \|^SUMMARY: ' "$dir/out.txt" | sed 's/^/    /'
        return 1
    fi
    local npass
    npass=$(grep -c '^PASS: ' "$dir/out.txt")
    if grep -q '^SUMMARY: .* 0 failures' "$dir/out.txt" && [ "$npass" -gt 0 ]; then
        CHECKS=$((CHECKS + npass))
        ok "$label：$npass 项断言全部通过"
        grep '^PASS: \|^SUMMARY: ' "$dir/out.txt" | sed 's/^/    /'
    else
        bad "$label：有断言失败"
        grep '^FAIL: \|^SUMMARY: ' "$dir/out.txt" | sed 's/^/    /'
        return 1
    fi
}

# check_lsda_shape <object file> <label>: confirm the GCC-style LSDA shape
check_lsda_shape() {
    local obj=$1 label=$2
    if readelf -x .gcc_except_table "$obj" | grep -q 'ff9b'; then
        ok "$label：LSDA 头为 ff 9b ...（TType=0x9b，GCC 同款）"
    else
        bad "$label：LSDA 头不是 ff 9b ..."
    fi
    if readelf -SW "$obj" | grep -q 'rela\.gcc_except_table'; then
        bad "$label：.gcc_except_table 内部有重定位（catch-all 的 null TType 项必须无重定位）"
    else
        ok "$label：.gcc_except_table 内部无重定位（null TType 项符合 GCC 写法）"
    fi
}

# -- 3) -no-pie set --
CFLAGS_BASE="-O2 -g -Wall -Wextra -Werror -funwind-tables"
if build_suite "$BUILD/nopie" "$CFLAGS_BASE -fno-pie" "-no-pie"; then
    ok "夹具编译 + 链接（-no-pie）"
    check_lsda_shape "$BUILD/nopie/z1_step2.o" "z1_step2（-no-pie）"
    check_lsda_shape "$BUILD/nopie/z1_step3.o" "z1_step3（-no-pie）"
    if readelf --debug-dump=frames "$BUILD/nopie/z1_step1.o" | grep -q '"zPR"'; then
        ok "z1_step1.o 的 CIE augmentation = \"zPR\"（0x1b 直连 personality、无 LSDA）"
    else
        bad "z1_step1.o 的 CIE augmentation 不对"
    fi
    if readelf --debug-dump=frames "$BUILD/nopie/z1_step2.o" | grep -qE 'Augmentation data: *9b'; then
        ok "z1_step2.o 的 CIE 用 0x9b 间接 personality（gcc 同款编码）"
    else
        bad "z1_step2.o 的 CIE personality 编码不是 0x9b"
    fi
    run_suite "$BUILD/nopie" "-no-pie"
else
    bad "夹具编译 + 链接（-no-pie）"
fi
echo

# -- 4) PIE set (same assertions; verifies pcrel/0x9b slots also work under PIE) --
if build_suite "$BUILD/pie" "$CFLAGS_BASE -fPIE" "-pie"; then
    ok "夹具编译 + 链接（PIE）"
    run_suite "$BUILD/pie" "PIE"
else
    bad "夹具编译 + 链接（PIE）"
fi
echo

# -- 5) real __gxx_personality_v0 cross-check --
# run_crosscheck <dir> <CFLAGS suffix> <link args> <label>
run_crosscheck() {
    local dir=$1 cflags=$2 lflags=$3 label=$4
    mkdir -p "$dir" || return 1
    "$CC" -c -Wa,--defsym,Z1_CROSSCHECK=1 "$HERE/z1_step2.S" \
        -o "$dir/z1_step2_cc.o" || return 1
    "$CXX" $cflags -c "$HERE/crosscheck_gxx.cpp" -o "$dir/crosscheck.o" || return 1
    "$CXX" $lflags -o "$dir/crosscheck" "$dir/crosscheck.o" "$dir/z1_step2_cc.o" || return 1
    local out rc
    out=$(timeout -s KILL 20 "$dir/crosscheck" 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ] && printf '%s' "$out" | grep -q '^\[crosscheck\] caught=0 lp_calls=1 fn_ret=7 z1_lp_seen=1$'; then
        ok "$label：真 __gxx_personality_v0 把夹具帧当 catch-all（LP 1 次、异常被吃掉）"
        printf '%s\n' "$out" | sed 's/^/    /'
    else
        bad "$label：真 gcc personality 交叉验证失败（rc=$rc）"
        printf '%s\n' "$out" | sed 's/^/    /'
        return 1
    fi
}

if command -v "$CXX" >/dev/null 2>&1; then
    if run_crosscheck "$BUILD/cc_nopie" "$CFLAGS_BASE -fno-pie" "-no-pie" "交叉验证（-no-pie）"; then :; fi
    echo
    if run_crosscheck "$BUILD/cc_pie" "$CFLAGS_BASE -fPIE" "-pie" "交叉验证（PIE）"; then :; fi
else
    bad "找不到 g++，无法做真 __gxx_personality_v0 交叉验证"
fi
echo

# -- 6) summary --
if [ "$FAILS" -eq 0 ]; then
    echo "==== 结果：全部 PASS（两套链接共 $CHECKS 项断言）===="
    exit 0
fi
echo "==== 结果：$FAILS 项失败（共 $CHECKS 项断言通过）===="
exit 1
