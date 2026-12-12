cmake_minimum_required(VERSION 3.28)
project(pyadamas LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

# ccache：透明加速重复编译（clean 重建/切分支/CI/worktree 初始化实测 13×）。
# 自动探测，-DPYADAMAS_USE_CCACHE=OFF 可关。不改编译 flags，行为零变化；
# 真实源码改动的增量不受影响（改动 TU 必然 miss）。详见 docs/compile-speed.md。
# R37b：launcher 优先指向仓库自带 wrapper（tools/ccache_wrapper.sh），它给 ccache 补
# CCACHE_BASEDIR/NOHASHDIR/COMPRESS/COMPILERCHECK 默认值，使不同 worktree 的同内容
# TU 能复用共享缓存（§25；直接用的 ccache 只有同路径同 build 目录才命中）。
# wrapper 不存在（旧 checkout）时退回裸 ccache，行为与 R36 相同。
option(PYADAMAS_USE_CCACHE "用 ccache 加速重复编译（自动探测，可关）" ON)
if(PYADAMAS_USE_CCACHE)
  find_program(PYADAMAS_CCACHE_EXECUTABLE ccache)
  if(PYADAMAS_CCACHE_EXECUTABLE)
    set(PYADAMAS_CCACHE_LAUNCHER "${PYADAMAS_CCACHE_EXECUTABLE}")
    set(_pa_ccache_wrapper "${CMAKE_CURRENT_SOURCE_DIR}/tools/ccache_wrapper.sh")
    if(EXISTS "${_pa_ccache_wrapper}")
      set(PYADAMAS_CCACHE_LAUNCHER "${_pa_ccache_wrapper}")
    endif()
    set(CMAKE_C_COMPILER_LAUNCHER "${PYADAMAS_CCACHE_LAUNCHER}")
    set(CMAKE_CXX_COMPILER_LAUNCHER "${PYADAMAS_CCACHE_LAUNCHER}")
  endif()
endif()

if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Debug CACHE STRING "Build type" FORCE)
endif()

# R19：编译器自身的 Release 档默认 -O2（编译速度优先；吞吐实测中性）。
# 依据 docs/compile-speed.md §18：-O2 生成码与 -O3 逐字节相同（12/12 基准）、
# 编译器自身吞吐差异在噪声内（-2.6%~+0.9%），而冷构建 C++ 工作量 −8.8%、
# 端到端墙钟 −6%。想要旧行为：-DPYADAMAS_RELEASE_O3=ON。
# 仅当用户没显式改过 CMAKE_CXX_FLAGS_RELEASE（仍是 CMake 默认的 -O3）时才改写。
option(PYADAMAS_RELEASE_O3 "用 -O3 构建编译器自身（默认 -O2，编译更快、吞吐中性）" OFF)
if(NOT PYADAMAS_RELEASE_O3 AND CMAKE_CXX_FLAGS_RELEASE MATCHES "^-O3")
  set(CMAKE_CXX_FLAGS_RELEASE "-O2 -DNDEBUG" CACHE STRING
      "编译器自身 Release 优化档（R19：默认 -O2；-DPYADAMAS_RELEASE_O3=ON 回 -O3）" FORCE)
endif()

# R20：编译器自身二进制的调试信息（-g）改为显式 opt-in，默认 Release 不带 -g。
# 依据 docs/compile-speed.md §19（R20 四轮同窗口配对，-O2 下）：-g 让 clean build 墙钟
# 中位 +38.1%（+31.7%~+53.8%）、链接 +3.6~5.5 s、`pyadamas` 体积 10.0 MB → 283.5 MB（28.35×；
# 隔离单 TU 口径 +45.4% CPU）；而 -g 只服务对
# 「pyadamas 自身」做 gdb/perf 源码级调试——用户程序的 DWARF（.loc/.cfi/.lsda、
# 函数级 traceback）由 codegen 发射，与编译器二进制是否 -g 无关（§18.7）。
# 需要调试编译器自身时：-DPYADAMAS_BUILD_DEBUGINFO=ON（等价旧做法
# -DCMAKE_CXX_FLAGS=-g，但后者会绕过本开关的默认口径，见下面的提示）。
option(PYADAMAS_BUILD_DEBUGINFO "为编译器自身二进制发射调试信息（-g；默认关：编译更快、体积小 28×）" OFF)
if(PYADAMAS_BUILD_DEBUGINFO)
  # 生效 flags 里已含 -g（如用户自己加过）就不重复追加；只动配置相关 flags，不动全局 CMAKE_CXX_FLAGS。
  if(NOT "${CMAKE_CXX_FLAGS} ${CMAKE_CXX_FLAGS_RELEASE}" MATCHES "(^| )-g([0-9]|gdb[0-9]*)?( |$)")
    set(CMAKE_CXX_FLAGS_RELEASE "${CMAKE_CXX_FLAGS_RELEASE} -g" CACHE STRING
        "编译器自身 Release flags（R19：-O2 -DNDEBUG；R20：-g 由 PYADAMAS_BUILD_DEBUGINFO 控制）" FORCE)
  endif()
else()
  # 默认不带 -g：清掉预设/旧缓存带进来的调试标志（保证 ON→OFF 切换后不粘在缓存里）。
  # 只在确实含 -g 时才重建 cache 变量——默认配置因此完全不触碰任何变量。
  if(CMAKE_CXX_FLAGS_RELEASE MATCHES "(^| )-g([0-9]|gdb[0-9]*)?( |$)")
    string(REPLACE " " ";" _pa_rel_tokens "${CMAKE_CXX_FLAGS_RELEASE}")
    set(_pa_rel_kept "")
    foreach(_pa_tok IN LISTS _pa_rel_tokens)
      if(NOT _pa_tok STREQUAL "" AND NOT _pa_tok MATCHES "^-g([0-9]|gdb[0-9]*)?$")
        list(APPEND _pa_rel_kept "${_pa_tok}")
      endif()
    endforeach()
    list(JOIN _pa_rel_kept " " _pa_rel_flags)
    if(NOT "${_pa_rel_flags}" STREQUAL "${CMAKE_CXX_FLAGS_RELEASE}")
      set(CMAKE_CXX_FLAGS_RELEASE "${_pa_rel_flags}" CACHE STRING
          "编译器自身 Release flags（R20：默认 -O2 -DNDEBUG，无 -g）" FORCE)
      message(WARNING
        "pyadamas: 已按默认口径从 CMAKE_CXX_FLAGS_RELEASE 移除 -g（现为 '${CMAKE_CXX_FLAGS_RELEASE}'）。"
        "需要编译器自身的调试信息请改用 -DPYADAMAS_BUILD_DEBUGINFO=ON。")
    endif()
  endif()
endif()
# 一致性提示：默认口径下 Release 不带 -g。若全局 flags（如旧 build/lead cache 里的
# -DCMAKE_CXX_FLAGS=-g）仍带调试信息，提示改用上面的开关（不静默改用户显式 flags）。
if(CMAKE_BUILD_TYPE STREQUAL "Release" AND NOT PYADAMAS_BUILD_DEBUGINFO)
  set(_pa_effective_flags "${CMAKE_CXX_FLAGS} ${CMAKE_CXX_FLAGS_RELEASE}")
  if(_pa_effective_flags MATCHES "(^| )-g([0-9]|gdb[0-9]*)?( |$)")
    message(WARNING
      "pyadamas: Release 编译 flags 仍含 -g（CMAKE_CXX_FLAGS='${CMAKE_CXX_FLAGS}'）。"
      "默认构建不发射编译器自身的调试信息；要调试 pyadamas 自身请用 -DPYADAMAS_BUILD_DEBUGINFO=ON，"
      "否则请把旧 cache 里的 -DCMAKE_CXX_FLAGS=-g 清掉。")
  endif()
endif()

set(PYADAMAS_SOURCES
  src/main.cpp
  src/backend/tag.cpp
  src/backend/impl.cpp
  src/common/target_abi.cpp
  src/common/pa_format.cpp
  src/common/ast_dump.cpp
  src/driver/util.cpp
  src/driver/link.cpp
  src/driver/build.cpp
  src/driver/build_units.cpp
  src/driver/build_parallel.cpp
  src/driver/build_unit.cpp
            src/driver/build_manifest.cpp
  src/driver/link_win64.cpp
  src/driver/build_cache.cpp
  src/driver/program_opts.cpp
  src/driver/progcache.cpp
  src/driver/modules.cpp
  src/driver/check.cpp
  src/driver/check_load.cpp
  src/driver/check_info.cpp
  src/driver/sha256.cpp
  src/driver/manifest.cpp
  src/driver/lock.cpp
  src/driver/lock_util.cpp
  src/typecheck/builtin_sigs.cpp
  src/syntax/parser.cpp
  src/syntax/stmt.cpp
  src/syntax/func.cpp
  src/syntax/expr.cpp
            src/syntax/expr_atom.cpp
            src/syntax/expr_container.cpp
            src/syntax/expr_fstring.cpp
  src/syntax/match.cpp
  src/typecheck/typecheck.cpp
  src/typecheck/tc_query.cpp
  src/typecheck/lambda_defer.cpp
            src/typecheck/typecheck_decls.cpp
            src/typecheck/typecheck_sig.cpp
  src/typecheck/literal.cpp
  src/typecheck/annotation.cpp
  src/typecheck/stmt.cpp
  src/typecheck/cstruct.cpp
  src/typecheck/narrow.cpp
  src/typecheck/contract.cpp
  src/typecheck/stmt_forms.cpp
            src/typecheck/stmt_try.cpp
  src/typecheck/stmt_import.cpp
  src/typecheck/expr.cpp
            src/typecheck/expr_ops.cpp
  src/typecheck/operators.cpp
  src/typecheck/expr_attr.cpp
  src/typecheck/call.cpp
  src/typecheck/mi_guard.cpp
  src/typecheck/infer.cpp
  src/typecheck/call_forms.cpp
            src/typecheck/call_value.cpp
  src/typecheck/call_modules.cpp
            src/typecheck/call_modules_cm.cpp
            src/typecheck/call_modules_json.cpp
  src/typecheck/call_method.cpp
            src/typecheck/call_method_table.cpp
            src/typecheck/call_method_seq.cpp
            src/typecheck/call_method_async.cpp
            src/typecheck/call_method_native.cpp
  src/typecheck/builtin.cpp
  src/typecheck/func.cpp
  src/typecheck/classdef.cpp
  src/typecheck/class_alias.cpp
  src/typecheck/dataclass.cpp
  src/typecheck/enum.cpp
  src/typecheck/fieldtype.cpp
  src/lower/impl_inline.cpp
  src/lower/lower.cpp
  src/lower/class_lower.cpp
  src/lower/mi_thunk.cpp
  src/lower/impl_util.cpp
  src/lower/impl_slots.cpp
  src/lower/borrow.cpp
            src/lower/str_iadd.cpp
            src/lower/list_suffix.cpp
  src/lower/borrow_classify.cpp
  src/lower/stmt.cpp
  src/lower/stmt_for.cpp
  src/lower/for_pairs.cpp
  src/lower/idiom.cpp
  src/lower/stmt_with.cpp
  src/lower/stmt_async.cpp
  src/lower/stmt_assign.cpp
  src/lower/exc.cpp
            src/lower/exc_raise.cpp
  src/lower/delete_ops.cpp
  src/lower/module/import.cpp
  src/lower/module/import_native.cpp
            src/lower/module/import_native_iter.cpp
  src/lower/module/import_stdlib.cpp
            src/lower/module/import_stdlib_coll.cpp
  src/lower/module/import_misc.cpp
            src/lower/module/import_misc_time.cpp
  src/lower/vthread.cpp
  src/lower/cpy.cpp
  src/lower/match.cpp
  src/lower/expr.cpp
            src/lower/expr_promote.cpp
  src/lower/expr_assign.cpp
            src/lower/expr_assign_target.cpp
  src/lower/expr_ops.cpp
            src/lower/expr_ops_eq.cpp
  src/lower/compare_ops.cpp
  src/lower/expr_container.cpp
  src/lower/expr_dunder.cpp
            src/lower/expr_convert.cpp
  src/lower/comp.cpp
  src/lower/call.cpp
            src/lower/call_list_adapt.cpp
  src/lower/call_asyncio.cpp
  src/lower/c_lazy.cpp
  src/lower/builtin/builtin.cpp
  src/lower/builtin/builtin_reflect.cpp
  src/lower/builtin/builtin_seq.cpp
  src/lower/builtin/builtin_container.cpp
  src/lower/builtin/builtin_text.cpp
  src/lower/builtin/builtin_misc.cpp
  src/lower/aggregate.cpp
            src/lower/aggregate_reduce.cpp
  src/lower/stmt_walk.cpp
  src/lower/method/method.cpp
            src/lower/method/method_value.cpp
            src/lower/method/method_super.cpp
            src/lower/method/method_cimport.cpp
  src/lower/method/method_native.cpp
  src/lower/method/method_containers.cpp
  src/lower/method/method_str.cpp
  src/lower/method/method_misc.cpp
  src/lower/print.cpp
            src/lower/print_seq.cpp
            src/lower/print_call.cpp
  src/lower/gen.cpp
            src/lower/gen_for.cpp
  src/lower/gen_async.cpp
            src/lower/gen_suspend.cpp
  src/lower/gen_spill.cpp
  src/opt/opt.cpp
  src/opt/forward.cpp
  src/opt/unroll.cpp
  src/opt/cse.cpp
  src/opt/tailr1.cpp
  src/ir/verify.cpp
  src/opt/rc.cpp
  src/opt/affine_ptr.cpp
  src/opt/and_chain.cpp
  src/opt/arg_hoist.cpp
    src/opt/dict_bump.cpp
    src/opt/dict_fuse.cpp
    src/opt/global_promote.cpp
    src/backend/live_interval.cpp
    src/backend/live_interval_build.cpp
  src/backend/mir.cpp
  src/backend/mir_emit.cpp
  src/opt/fold.cpp
  src/opt/ifconv.cpp
  src/opt/parity_fuse.cpp
  src/opt/exc_direct.cpp
  src/opt/inline.cpp
  src/opt/loop.cpp
  src/opt/loop_ptr.cpp
  src/opt/itup_load.cpp
src/opt/loop_rotate.cpp
src/opt/intloop.cpp
    src/opt/intloop_bce.cpp
    src/opt/intloop_bce_ilv.cpp
    src/opt/intloop_bce_guard.cpp
    src/opt/intloop_bce_shift.cpp
            src/opt/shape_inert.cpp
  src/opt/devirt.cpp
  src/opt/stats.cpp
  src/backend/codegen.cpp
            src/backend/codegen_eh.cpp
  src/backend/regalloc.cpp
            src/backend/regalloc_report.cpp
  src/backend/regalloc_scan.cpp
  src/backend/regalloc_temp.cpp
            src/backend/regalloc_cls.cpp
  src/backend/ra_opt.cpp
  src/backend/block.cpp
  src/backend/param_pin.cpp
  src/backend/gen_block.cpp
            src/backend/block_shim.cpp
  src/backend/layout.cpp
  src/backend/fuse.cpp
  src/backend/guard_fuse.cpp
  src/backend/comment.cpp
  src/backend/ops.cpp
            src/backend/ops_cmp.cpp
  src/backend/store.cpp
  src/backend/div_const.cpp
  src/backend/int_fixed.cpp
  src/backend/big.cpp
  src/backend/call.cpp
            src/backend/call_inst.cpp
  src/backend/call_abi.cpp
  src/backend/cffi.cpp
  src/backend/index.cpp
  src/backend/vcall_inline.cpp
  src/backend/vect.cpp
  src/backend/vect_affine.cpp
  src/backend/vect_avx2.cpp
  src/backend/vect_avx2f.cpp
  src/backend/vect_avx512.cpp
  src/backend/vect_gates.cpp
  src/backend/vect_hoist.cpp
  src/backend/vect_jvec.cpp
  src/backend/vect_planner.cpp
            src/backend/vect_planner_pred.cpp
  src/backend/vect_planner_loop.cpp
  src/backend/vect_planner_slp.cpp
  src/backend/vect_planner_body.cpp
  src/backend/vect_planner_alias.cpp
  src/backend/masked.cpp
  src/backend/vect_planner_stride.cpp
  src/backend/vect_planner_intfast.cpp
  src/backend/vect_rules_test.cpp
  src/backend/call_rt.cpp
            src/backend/call_rt_helpers.cpp
  src/backend/call_rc.cpp
  src/backend/inline_containers.cpp
  src/backend/mach_emit.cpp
  src/ir/ir.cpp
  src/syntax/desugar.cpp
  src/syntax/desugar_scan.cpp
  src/syntax/desugar_lambda_annot.cpp
  src/ir/module.cpp
            src/ir/module_symbols.cpp
  src/ir/module_map.cpp
  src/ir/deps_json.cpp
  src/ir/version.cpp
  src/cimport/cimport.cpp
            src/cimport/native_sigs.cpp
            src/cimport/native_sigs_parse.cpp
  src/cimport/cdecl.cpp
  src/cimport/cdecl_parse.cpp
  src/cimport/cdecl_types.cpp
  src/cimport/cdecl_eval.cpp
  src/backend/eh_emit.cpp
)

# 编译器在运行时需要 rt.o 的绝对路径；运行时按职责拆成多个 .c，
# 分别编译成可重定位对象后再用 ld -r 合成一个 rt.o。
set(PYADAMAS_RT_OBJ "${CMAKE_BINARY_DIR}/rt.o")
set(PYADAMAS_MODCACHE_DIR "${CMAKE_BINARY_DIR}/modcache")
# R38b：编译期 stdlib 路径（只在生成 TU pyadamas_build_config.cpp 里出现）。
set(PYADAMAS_STDLIB_DIR "${CMAKE_SOURCE_DIR}/stdlib")
option(PYADAMAS_WERROR "把编译告警当作错误（默认开）" ON)

# 运行时用：生成代码里存在调用点 %rsp 未按 16 字节对齐
# 的情况（协程/生成器路径）。GCC 15 在运行时函数里用 movaps 溢出 SSE，
# 调用方不对齐就直接 #GP 崩溃（Debian 13 + gcc 15 实测 24_async SIGSEGV；
# gcc 14 恰好没用 movaps，所以一直没暴露）。这是止血措施，根因仍需修
# codegen 的调用点对齐。
if(PYADAMAS_WERROR)
  set(PYADAMAS_RT_WERROR -Werror)
else()
  set(PYADAMAS_RT_WERROR "")
endif()

set(PYADAMAS_RT_PARTS core exc eh gen async task fd agen str list dict slice class math complex buffer format file random os subprocess time stdlib json re functools datetime deque hash debug personality diag cpy cffi vthread any lang big del templ net dyn)
# add_custom_command 不会自动继承 CMAKE_<LANG>_COMPILER_LAUNCHER；
# 手动把 ccache 之类的 launcher 接到运行时编译上（未设置时展开为空，行为不变）。
set(PYADAMAS_RT_LAUNCHER "")
if(CMAKE_C_COMPILER_LAUNCHER)
  set(PYADAMAS_RT_LAUNCHER ${CMAKE_C_COMPILER_LAUNCHER})
endif()
# R34：运行期一律用 local-exec TLS 模型。运行期 TLS 变量（内联池头/计数、
# 每-M 堆状态等）都定义在最终链接的可执行文件里，偏移链接期即定；默认模型
# 下 GCC 每个 TLS 访问要先 movabs 取偏移再 fs: 间址（2 条），local-exec 是
# 一条 fs:offset。生成代码侧的 TLS 访问本来就是同一口径（tls_sym 直接发
# fs: 偏移），因此不引入新约束：pyadamas 只产出可执行文件，不产出共享库。
# 实测 queue_sim：self_suffix hot 路径 4 次 TLS 访问省 4 条/次（Ir −2.96M）。
# win64 走另一套 mingw 交叉编译路径，不受影响；ASan/分配器调试变体保持默认
# 模型（只服务测试，无性能意义，避免与插桩的 TLS 处理交互）。
set(PYADAMAS_RT_TLS "-ftls-model=local-exec")
set(PYADAMAS_RT_OBJS "")
foreach(part ${PYADAMAS_RT_PARTS})
  set(rt_obj "${CMAKE_BINARY_DIR}/rt_${part}.o")
  # 运行时不再依赖帧指针：traceback 走 .eh_frame（libgcc 的
  # _Unwind_Backtrace），由编译器自己决定要不要 rbp。
  set(rt_fp "")
  # 0.891：只对 rt_exc.c 关 _FORTIFY_SOURCE——glibc 的 __longjmp_chk 按 OS 线程栈
  # 做栈帧校验，vthread 的 mmap 栈会被误判成「longjmp 到未初始化栈帧」而 abort。
  # 异常跳转是运行时的受控用途；其余运行时文件保持 fortify。
  set(rt_fortify "")
  if(part STREQUAL "exc")
    set(rt_fortify "-U_FORTIFY_SOURCE;-D_FORTIFY_SOURCE=0")
  endif()
  # -ffunction-sections/-fdata-sections：每函数/每数据独立段（.text.foo /
  # .data.foo），链接期 --gc-sections 才能按函数剥掉用户程序未用到的运行时
  # （slim 轮；ld -r 合并保留段名粒度，已验证）。不带 --gc-sections 时链接器
  # 照旧把这些段并进 .text/.data，功能零变化。
  add_custom_command(
    OUTPUT "${rt_obj}"
    COMMAND ${PYADAMAS_RT_LAUNCHER} ${CMAKE_C_COMPILER} -O2 -Wall -Wextra ${PYADAMAS_RT_WERROR} ${rt_fp}
            ${PYADAMAS_RT_TLS} -ffunction-sections -fdata-sections ${rt_fortify}
            -I "${CMAKE_SOURCE_DIR}/runtime"
            -c "${CMAKE_SOURCE_DIR}/runtime/rt_${part}.c" -o "${rt_obj}"
    DEPENDS "${CMAKE_SOURCE_DIR}/runtime/rt_${part}.c"
            "${CMAKE_SOURCE_DIR}/runtime/rt_internal.h"
    COMMENT "Building pyadamas runtime rt_${part}.o"
    VERBATIM
  )
  list(APPEND PYADAMAS_RT_OBJS "${rt_obj}")
endforeach()
add_custom_command(
  OUTPUT "${PYADAMAS_RT_OBJ}"
  COMMAND ${CMAKE_LINKER} -r -o "${PYADAMAS_RT_OBJ}" ${PYADAMAS_RT_OBJS}
  DEPENDS ${PYADAMAS_RT_OBJS}
  COMMENT "Combining pyadamas runtime rt.o"
  VERBATIM
)
add_custom_target(pyadamas_rt ALL DEPENDS "${PYADAMAS_RT_OBJ}")

# ── Win64 最小运行期（0.739）─────────────────────────────────────────
# 有 mingw 交叉工具链时构建 rt_win_min.o（hello-world 级：打印/静态字符串/
# 空 RC/GC 生命周期），供 `--target=win64` 链接 .exe。缺工具链时该目标不存在，
# 编译器在链接时会给出明确错误（见 driver/build.cpp）。
find_program(PYADAMAS_WIN64_CC NAMES x86_64-w64-mingw32-gcc)
if(PYADAMAS_WIN64_CC)
  set(PYADAMAS_RT_WIN_MIN_OBJ "${CMAKE_BINARY_DIR}/rt_win_min.o")
  add_custom_command(
    OUTPUT "${PYADAMAS_RT_WIN_MIN_OBJ}"
    COMMAND "${PYADAMAS_WIN64_CC}" -O2 -Wall -Wextra -Werror
            -c "${CMAKE_SOURCE_DIR}/runtime/win_min/rt_win_min.c"
            -o "${PYADAMAS_RT_WIN_MIN_OBJ}"
    DEPENDS "${CMAKE_SOURCE_DIR}/runtime/win_min/rt_win_min.c"
    COMMENT "Building pyadamas win64 minimal runtime"
    VERBATIM)
  add_custom_target(pyadamas_rt_win_min ALL DEPENDS "${PYADAMAS_RT_WIN_MIN_OBJ}")
  # Win64 全运行期（0.742）：除 rt_os.c（POSIX 目录/文件 API 未移植）外的全部
  # runtime/*.c 用 mingw 交叉编译成静态库；链接时优先于 rt_win_min.o。
  set(PYADAMAS_RT_WIN64_FULL_OBJ "${CMAKE_BINARY_DIR}/rt_win64_full.a")
  file(GLOB _pa_rt_win_srcs CONFIGURE_DEPENDS "${CMAKE_SOURCE_DIR}/runtime/*.c")
  file(GLOB _pa_rt_win_shim_srcs CONFIGURE_DEPENDS
       "${CMAKE_SOURCE_DIR}/runtime/win_shim/*.c"
       "${CMAKE_SOURCE_DIR}/runtime/win_shim/*.h"
       "${CMAKE_SOURCE_DIR}/runtime/win_shim/*/*.h")
  # 并行构建（tools/build_win64_rt.sh）：单文件 mingw 编译 + 时间戳跳过 + xargs -P；
  # 串行 execute_process 曾让 clean build 多花 ~50s。
  # R38b：交叉编译经 ccache（与 Linux 构建同一套 tools/ccache_wrapper.sh），新 build
  # 目录/新 worktree 可命中共享缓存（本机 ~13 s → ~1 s）；PYADAMAS_USE_CCACHE=OFF 或
  # ccache 缺失时 LAUNCHER 为空 = 直编，与 R37 前一致。
  add_custom_command(
    OUTPUT "${PYADAMAS_RT_WIN64_FULL_OBJ}"
    COMMAND "${CMAKE_COMMAND}" -E env
            CC=${PYADAMAS_WIN64_CC}
            LAUNCHER=${PYADAMAS_CCACHE_LAUNCHER}
            SRC_DIR=${CMAKE_SOURCE_DIR}/runtime
            OBJ_DIR=${CMAKE_BINARY_DIR}/win64_rt
            OUT=${PYADAMAS_RT_WIN64_FULL_OBJ}
            AR=${CMAKE_AR}
            bash ${CMAKE_SOURCE_DIR}/tools/build_win64_rt.sh
    DEPENDS ${_pa_rt_win_srcs} ${_pa_rt_win_shim_srcs} "${CMAKE_SOURCE_DIR}/tools/build_win64_rt.sh"
    COMMENT "Building pyadamas win64 full runtime archive"
    VERBATIM)
  add_custom_target(pyadamas_rt_win64 ALL DEPENDS "${PYADAMAS_RT_WIN64_FULL_OBJ}")
endif()

# 插桩版运行时：给 `--asan` 用。
#
# 默认的 rt.o 不带任何 sanitizer 插桩，于是**运行时内部**（RC/GC/列表/
# 字典的指针操作）的内存错误 ASan 完全看不到 —— 只有生成代码那一侧被检查。
# 0.216 那个 bug 能抓到纯属运气：出错点在生成代码调 pa_rc_temp 的地方。
#
# 这里把同样的源文件用 -fsanitize=address 重编一遍，合成 rt_asan.o。
# 编译器在 --asan 模式下链接它而不是 rt.o。
#
# R22：ASan / 分配器调试版运行期只在 `--asan` / PYADAMAS_CANARY / PYADAMAS_GUARD
# 时才会被链接，但此前挂 `ALL`，每次 clean build 都把同一批 42 个 .c 重编一遍
# （R21 §20.2：两变体合计 130.8 CPU·s = 8.4%，≈16 s@J=8）。这里改为**按需**
# target（pyadamas_rt_asan / pyadamas_rt_debug），默认 all 不再构建：
#   * tests/run_tests.sh 在 PYADAMAS_TEST_ASAN=1 / PYADAMAS_CANARY|GUARD 时自动补构建；
#   * tools/checkall.sh --asan 在构建闸门里显式补构建；
#   * ctest 的 progcache 用例（会跑 `build --asan`）用 fixture 按需构建。
# 想恢复 R21 前的「默认全建」行为：-DPYADAMAS_RT_VARIANTS_ALL=ON。
option(PYADAMAS_RT_VARIANTS_ALL "把 ASan/分配器调试版运行期也纳入默认构建（R22 前行为；默认关，按需 target pyadamas_rt_asan/pyadamas_rt_debug）" OFF)
set(PYADAMAS_RT_ASAN_OBJ "${CMAKE_BINARY_DIR}/rt_asan.o")
set(PYADAMAS_RT_ASAN_OBJS "")
foreach(part ${PYADAMAS_RT_PARTS})
  set(rt_obj "${CMAKE_BINARY_DIR}/rt_asan_${part}.o")
  add_custom_command(
    OUTPUT "${rt_obj}"
    # -Wno-clobbered：ASan + -O1 下 gcc 会对 setjmp 附近的局部变量报
    # 「might be clobbered by longjmp」。运行时的生成器/协程确实在 setjmp
    # 保护里用局部变量，但那是**有意**的（值都放在 jmp_buf 之外的帧槽），
    # 而且普通 rt.o 用 -O2 不报。这里只对插桩版关掉这个噪音。
    COMMAND ${PYADAMAS_RT_LAUNCHER} ${CMAKE_C_COMPILER} -O1 -g -fsanitize=address -fno-omit-frame-pointer -mstackrealign
            -ffunction-sections -fdata-sections ${rt_fortify}
            -Wall -Wextra -Wno-clobbered ${PYADAMAS_RT_WERROR}
            -I "${CMAKE_SOURCE_DIR}/runtime"
            -c "${CMAKE_SOURCE_DIR}/runtime/rt_${part}.c" -o "${rt_obj}"
    DEPENDS "${CMAKE_SOURCE_DIR}/runtime/rt_${part}.c"
            "${CMAKE_SOURCE_DIR}/runtime/rt_internal.h"
    COMMENT "Building pyadamas runtime rt_asan_${part}.o"
    VERBATIM
  )
  list(APPEND PYADAMAS_RT_ASAN_OBJS "${rt_obj}")
endforeach()
add_custom_command(
  OUTPUT "${PYADAMAS_RT_ASAN_OBJ}"
  COMMAND ${CMAKE_LINKER} -r -o "${PYADAMAS_RT_ASAN_OBJ}" ${PYADAMAS_RT_ASAN_OBJS}
  DEPENDS ${PYADAMAS_RT_ASAN_OBJS}
  COMMENT "Combining pyadamas runtime rt_asan.o"
  VERBATIM
)
add_custom_target(pyadamas_rt_asan DEPENDS "${PYADAMAS_RT_ASAN_OBJ}")

# 分配器调试版运行时：canary / guard page（PYADAMAS_CANARY / PYADAMAS_GUARD）。
#
# 和 rt.o 用同一批源文件，多一个 -DPYADAMAS_ALLOC_DEBUG=1：
#   * 所有 rc_alloc* / 释放路径换成尾部 canary 或「尾对齐 + PROT_NONE
#     guard page」的分配器；
#   * 默认 rt.o 完全不含这些代码（钩子宏展开成裸 malloc/free），
#     所以两个开关关掉时生成程序的指令数与改动前逐项相同。
# 编译器只在环境变量非空时链接它而不是 rt.o（见 driver/build.cpp）；
# 典型用法：PYADAMAS_CANARY=1 bash tests/run_tests.sh ...
set(PYADAMAS_RT_DEBUG_OBJ "${CMAKE_BINARY_DIR}/rt_allocdbg.o")
set(PYADAMAS_RT_DEBUG_OBJS "")
foreach(part ${PYADAMAS_RT_PARTS})
  set(rt_obj "${CMAKE_BINARY_DIR}/rt_debug_${part}.o")
  add_custom_command(
    OUTPUT "${rt_obj}"
    COMMAND ${PYADAMAS_RT_LAUNCHER} ${CMAKE_C_COMPILER} -O2 -g -DPYADAMAS_ALLOC_DEBUG=1
            -ffunction-sections -fdata-sections ${rt_fortify}
            -Wall -Wextra ${PYADAMAS_RT_WERROR}
            -I "${CMAKE_SOURCE_DIR}/runtime"
            -c "${CMAKE_SOURCE_DIR}/runtime/rt_${part}.c" -o "${rt_obj}"
    DEPENDS "${CMAKE_SOURCE_DIR}/runtime/rt_${part}.c"
            "${CMAKE_SOURCE_DIR}/runtime/rt_internal.h"
    COMMENT "Building pyadamas runtime rt_debug_${part}.o"
    VERBATIM
  )
  list(APPEND PYADAMAS_RT_DEBUG_OBJS "${rt_obj}")
endforeach()
add_custom_command(
  OUTPUT "${PYADAMAS_RT_DEBUG_OBJ}"
  COMMAND ${CMAKE_LINKER} -r -o "${PYADAMAS_RT_DEBUG_OBJ}" ${PYADAMAS_RT_DEBUG_OBJS}
  DEPENDS ${PYADAMAS_RT_DEBUG_OBJS}
  COMMENT "Combining pyadamas runtime rt_allocdbg.o"
  VERBATIM
)
add_custom_target(pyadamas_rt_debug DEPENDS "${PYADAMAS_RT_DEBUG_OBJ}")

# ── R38b：构建期绝对路径收敛到 1 个生成 TU ──────────────────────────────
# rt.o / rt_asan.o / rt_allocdbg.o / win64 两个运行期对象 / 交叉 gcc / modcache /
# stdlib 这 8 个值以前是 target_compile_definitions 里传给**每个** TU 的 -D 宏；
# 宏值含 build 目录与仓库根的绝对路径，两个同内容 worktree 的编译命令必然不同，
# ccache direct 模式因此只能让 12 个内嵌路径的 TU 退回预处理模式（docs/compile-speed.md §25）。
# 现在路径只在 build/pyadamas_build_config.cpp 里出现一次（configure_file 生成），
# 其余 TU 经 common/build_config.h 的访问器读取 → 预处理输出跨 worktree 相同。
if(PYADAMAS_WIN64_CC)
  set(PYADAMAS_HAS_WIN64_RT true)
else()
  set(PYADAMAS_HAS_WIN64_RT false)
  # find_program 未命中时值是 <VAR>-NOTFOUND，别把这个串写进生成源码。
  set(PYADAMAS_WIN64_CC "")
endif()
configure_file(
  "${CMAKE_CURRENT_SOURCE_DIR}/cmake/pyadamas_build_config.cpp.in"
  "${CMAKE_CURRENT_BINARY_DIR}/pyadamas_build_config.cpp"
  @ONLY)

# R22：需要一次构建齐两变体时（CI 预热/本地调试）用聚合 target；
# 只有显式 -DPYADAMAS_RT_VARIANTS_ALL=ON 才挂回默认 all（R21 前行为）。
if(PYADAMAS_RT_VARIANTS_ALL)
  add_custom_target(pyadamas_rt_variants ALL
    DEPENDS "${PYADAMAS_RT_ASAN_OBJ}" "${PYADAMAS_RT_DEBUG_OBJ}")
endif()



option(PYADAMAS_PCH "预编译公共标准库头（每个配置独立 PCH，flags 自动匹配）" OFF)
# R10：PCH 二级选项 —— 在标准库头之外再把高扇入项目头（common/pa_format.h、
# common/token.h、common/ast.h、common/type.h、cimport/cimport.h、ir/module.h）预编译。
# 单 TU -fsyntax-only 实测比只预编译 std 头再快一截（见 docs/compile-speed.md §15），
# 但项目头一改就整份 PCH 失效（多花一次 PCH 构建），所以只在冷构建/CI 显式开。
# 默认 OFF；PYADAMAS_PCH=OFF 时本选项无效果。与 ccache 互斥的结论不变。
option(PYADAMAS_PCH_PROJECT "PCH 额外包含高扇入项目头（需 PYADAMAS_PCH=ON）" OFF)
option(PYADAMAS_MODULE_SCAN "C++23 模块扫描（项目未用 C++ modules；默认关：省 89 遍 -E 扫描、去掉 -fmodules-ts 注入、兼容 ccache）" OFF)

# R38b：生成 TU 承载 build 目录/仓库根的绝对路径（见上面的 configure_file）。
add_executable(pyadamas ${PYADAMAS_SOURCES}
               "${CMAKE_CURRENT_BINARY_DIR}/pyadamas_build_config.cpp")

# R25：unity build（`-DCMAKE_UNITY_BUILD=ON`）实验支持。cimport 的 cdecl 解析器自带
# `struct Tok`（cdecl_internal.h），与 common/token.h 的 `enum class Tok` 同名不同类；
# 平时靠"每个 .cpp 各自是独立 TU"隔离，unity 合并后同一 TU 内同名 → 实测单批 284 处
# error（unity_27_cxx.cxx）。这三个 TU 在 PCH 方案里已 SKIP_PRECOMPILE_HEADERS，unity
# 模式同样排除（SKIP_UNITY_BUILD_INCLUSION）。默认构建（unity 关）零影响。
# 详见 docs/compile-speed.md §22.6。
if(CMAKE_UNITY_BUILD)
  set_source_files_properties(
    src/cimport/cdecl.cpp src/cimport/cdecl_parse.cpp src/cimport/cdecl_eval.cpp
    PROPERTIES SKIP_UNITY_BUILD_INCLUSION TRUE)
endif()
if(PYADAMAS_PCH)
  # 只预编译标准库头（src/common/pch_std.h）。CMake 按 target 的编译 flags 为每个
  # 配置生成独立 PCH（dev/release 的 -O 各自匹配），不会重蹈跨 -O 复用
  # 被 GCC 静默拒绝的覆辙。0.730 复测（format 收敛后）：全量 clean build -7.5%、
  # 单 TU 重编 -8~-18%；但 PCH 编译对 ccache 不可缓存（实测 100% uncacheable），
  # 会抵消 ccache 在日常编辑上的收益 —— 所以默认仍 OFF，冷构建/CI 可显式 -DPYADAMAS_PCH=ON。
  # 数据见 docs/compile-speed.md §11。
  if(PYADAMAS_PCH_PROJECT)
    # 二级 PCH：std 头 + 高扇入项目头。注意它包含 ir/module.h 的符号命名部分；
    # 接口编解码的 <expected>/<functional> 已拆到 ir/module_io.h，不进 PCH。
    target_precompile_headers(pyadamas PRIVATE src/common/pch_project.h)
    # cdecl 解析器有三处自己的 `struct Tok`（cdecl_internal.h），与 common/token.h
    # 的 `enum class Tok` 同名不同类；这三个 TU 不能吃含 token.h 的 PCH，显式跳过。
    set_source_files_properties(
      src/cimport/cdecl.cpp src/cimport/cdecl_parse.cpp src/cimport/cdecl_eval.cpp
      PROPERTIES SKIP_PRECOMPILE_HEADERS TRUE)
  else()
    target_precompile_headers(pyadamas PRIVATE src/common/pch_std.h)
  endif()
endif()
if(NOT PYADAMAS_MODULE_SCAN)
  # 源码里没有任何 C++ module 声明/import。CMake 4 对 C++23 默认开模块扫描：
  # 每个 TU 多一遍 -E 扫描（89 遍），编译命令注入 -fmodules-ts/-fmodule-mapper，
  # 且 ccache 见 -fmodules-ts 一律拒缓存。显式关闭对行为零影响。
  set_target_properties(pyadamas PROPERTIES CXX_SCAN_FOR_MODULES OFF)
endif()
# R38b：rt.o / rt_asan.o / rt_allocdbg.o / win64 运行期对象与交叉 gcc 的路径不再
# 作为 -D 宏传给每个 TU，改由生成 TU（pyadamas_build_config.cpp）单点提供。
target_include_directories(pyadamas PRIVATE src "${CMAKE_CURRENT_BINARY_DIR}")
target_compile_options(pyadamas PRIVATE -Wall -Wextra)

# 改 CHANGELOG 必须触发重新 configure：版本字符串进 deps --json 与缓存键，
# 而 file(STRINGS) 只在 configure 阶段求值；不登记依赖的话 ninja 会判定
# 「无工作」，二进制一直报旧版本（0.476 之前实测报 0.469）。
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
             "${CMAKE_CURRENT_SOURCE_DIR}/CHANGELOG.md")

# 编译器版本：从 CHANGELOG 首条 "## [x.y]" 推导，避免手抄版本号漂移。
# deps --json 的 compiler.version 直接用它（消费方据此判断兼容性）。
file(STRINGS "${CMAKE_CURRENT_SOURCE_DIR}/CHANGELOG.md" _pa_ver_line
     REGEX "^## \\[[0-9]+\\.[0-9]+" LIMIT_COUNT 1)
if(_pa_ver_line)
  string(REGEX MATCH "[0-9]+\\.[0-9]+" PYADAMAS_VERSION "${_pa_ver_line}")
else()
  set(PYADAMAS_VERSION "dev")
endif()
message(STATUS "pyadamas version: ${PYADAMAS_VERSION}")

# 版本串只生成一个头、只被 src/ir/version.cpp 包含（见该文件与模板注释）：
# 改 CHANGELOG 版本号只重编 1 个 TU + 重链；旧方案把版本宏写进全部 TU
# 的编译命令，每次发版 = 全量 ~160 TU 的 ccache 失效。
configure_file(
  "${CMAKE_CURRENT_SOURCE_DIR}/cmake/pyadamas_version.h.in"
  "${CMAKE_CURRENT_BINARY_DIR}/pyadamas_version.h"
  @ONLY)

# R38b：PYADAMAS_RT_OBJ / PYADAMAS_MODCACHE_DIR / PYADAMAS_STDLIB_DIR 同样改由生成
# TU 单点提供（跨 worktree ccache direct 命中的前提：编译命令里不再有绝对路径）。
# R22：rt_asan.o / rt_allocdbg.o 已不随默认构建产出（按需 target 见上），
# 编译器只把它们当链接期可选对象；唯一必须就绪的默认运行时是 pyadamas_rt。
add_dependencies(pyadamas pyadamas_rt)

# ── 直接调用 ld 链接（吞吐）────────────────────────────────────────
#
# 一次 build 的链接是 36 ms：ld.bfd 25 ms + gcc 驱动（specs 解析/库搜索/
# 两次 exec）11 ms。驱动那部分对「每次编译都链一次短命程序」是纯开销，
# 这里在配置期用 -print-file-name / -print-search-dirs 复刻出 gcc 实际
# 传给 ld 的命令行（crt 文件、-L 目录、-pie -z now -z relro --build-id），
# 运行期直接 exec ld。探测不到就留空前缀，驱动自动回退 cc（行为不变）。
option(PYADAMAS_DIRECT_LD "直接调用 ld 链接生成程序（省 gcc 驱动开销；探测失败自动回退 cc）" ON)
if(PYADAMAS_DIRECT_LD)
  find_program(PYADAMAS_LD_EXECUTABLE NAMES ld ld.bfd)
  if(PYADAMAS_LD_EXECUTABLE)
    set(_pa_crt_ok TRUE)
    foreach(_pa_crt Scrt1.o crti.o crtbeginS.o crtendS.o crtn.o)
      execute_process(COMMAND ${CMAKE_C_COMPILER} -print-file-name=${_pa_crt}
                      OUTPUT_VARIABLE _pa_p OUTPUT_STRIP_TRAILING_WHITESPACE)
      if(_pa_p STREQUAL _pa_crt OR NOT EXISTS "${_pa_p}")
        set(_pa_crt_ok FALSE)
      endif()
      set(_pa_${_pa_crt} "${_pa_p}")
    endforeach()
    # 汇编器路径（直调 as 省一次 gcc 驱动；找不到就用 cc -c）。
    execute_process(COMMAND ${CMAKE_C_COMPILER} -print-prog-name=as
                    OUTPUT_VARIABLE _pa_as OUTPUT_STRIP_TRAILING_WHITESPACE)
    if(_pa_as AND EXISTS "${_pa_as}")
      get_filename_component(PYADAMAS_AS_EXECUTABLE "${_pa_as}" REALPATH)
    endif()
    # 装载器路径必须与 gcc 写进 .interp 的逐字节一致（否则二进制不同）：
    # gcc 的 specs 固定用 /lib64/ld-linux-x86-64.so.2。-print-file-name 返回的
    # 是未经归一化的长路径（/usr/lib/gcc/.../../../../x86_64-linux-gnu/...），
    # 直接用它会让 .interp 变长、后续所有段偏移都变。
    if(EXISTS "/lib64/ld-linux-x86-64.so.2")
      set(_pa_loader "/lib64/ld-linux-x86-64.so.2")
    else()
      execute_process(COMMAND ${CMAKE_C_COMPILER} -print-file-name=ld-linux-x86-64.so.2
                      OUTPUT_VARIABLE _pa_loader OUTPUT_STRIP_TRAILING_WHITESPACE)
      get_filename_component(_pa_loader "${_pa_loader}" REALPATH)
    endif()
    execute_process(COMMAND ${CMAKE_C_COMPILER} -print-search-dirs
                    OUTPUT_VARIABLE _pa_dirs)
    # R32（启动开销）：unwinder 用静态 libgcc_eh.a 代替动态 libgcc_s.so。
    # 生成程序只有 traceback/_Unwind 用得到它；静态拷贝零 .so 装载成本
    # （实测 hello 级程序启动 −0.05ms、−1 个 NEEDED）。找不到 libgcc_eh.a
    # 时回退原来的动态写法，行为不变。
    set(_pa_gcc_eh "--push-state --as-needed -lgcc_s --pop-state")
    execute_process(COMMAND ${CMAKE_C_COMPILER} -print-file-name=libgcc_eh.a
                    OUTPUT_VARIABLE _pa_gcc_eh_path OUTPUT_STRIP_TRAILING_WHITESPACE)
    if(_pa_gcc_eh_path MATCHES "/" AND EXISTS "${_pa_gcc_eh_path}")
      set(_pa_gcc_eh "-Bstatic -lgcc_eh -Bdynamic")
    endif()
    set(_pa_libdirs "")
    if(_pa_dirs MATCHES "libraries: =([^\n]+)")
      string(REPLACE ":" ";" _pa_list "${CMAKE_MATCH_1}")
      foreach(_pa_d IN LISTS _pa_list)
        if(EXISTS "${_pa_d}")
          string(APPEND _pa_libdirs " -L${_pa_d}")
        endif()
      endforeach()
    endif()
    if(_pa_crt_ok AND EXISTS "${_pa_loader}")
      set(PYADAMAS_LD_FLAGS
          "--eh-frame-hdr --build-id -m elf_x86_64 --hash-style=gnu --as-needed -dynamic-linker ${_pa_loader} -pie -z now -z relro${_pa_libdirs} ${_pa_Scrt1.o} ${_pa_crti.o} ${_pa_crtbeginS.o}")
      set(PYADAMAS_LD_TAIL
          "-lgcc ${_pa_gcc_eh} -lc -lgcc ${_pa_gcc_eh} ${_pa_crtendS.o} ${_pa_crtn.o}")
      message(STATUS "pyadamas: 直接 ld 链接已启用（${PYADAMAS_LD_EXECUTABLE}）")
    else()
      message(STATUS "pyadamas: 直接 ld 链接探测失败，继续用 cc 链接")
    endif()
  endif()
endif()
# 探测结果编进编译器（driver/link.cpp 用；探测失败时为空串 → 回退 cc）。
target_compile_definitions(pyadamas PRIVATE
  PYADAMAS_AS_EXECUTABLE="${PYADAMAS_AS_EXECUTABLE}"
  PYADAMAS_LD_EXECUTABLE="${PYADAMAS_LD_EXECUTABLE}"
  PYADAMAS_LD_FLAGS="${PYADAMAS_LD_FLAGS}"
  PYADAMAS_LD_TAIL="${PYADAMAS_LD_TAIL}"
)

# 静态链接 libstdc++（吞吐）：编译器每次被调用都要经动态装载器解析
# libstdc++.so.6 的 ~800 个符号（实测占进程启动 ~1.2 ms，占一次
# "pyadamas check" 的 ~30%）。静态链接后启动指令数 5.0M→3.2M、cycles
# -27%，tests/run 227 例逐文件 check 473.9→365.9 ms（-22.8%）。
# 不改任何代码生成/运行时行为（生成的程序仍动态链接），-DPYADAMAS_STATIC_LIBSTDCXX=OFF 可关。
option(PYADAMAS_STATIC_LIBSTDCXX "静态链接 libstdc++，省编译器进程启动的符号解析" ON)
if(PYADAMAS_STATIC_LIBSTDCXX AND CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  target_link_options(pyadamas PRIVATE -static-libstdc++)
endif()


if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  target_compile_options(pyadamas PRIVATE -Wshadow -Wnon-virtual-dtor
                                      -Wold-style-cast -Wcast-qual)
  if(PYADAMAS_WERROR)
    target_compile_options(pyadamas PRIVATE -Werror)
  endif()
endif()

enable_testing()
find_program(BASH_EXECUTABLE bash REQUIRED)
add_test(
  NAME pyadamas_suite
  COMMAND "${BASH_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/run_tests.sh"
          "${CMAKE_BINARY_DIR}" "$<TARGET_FILE:pyadamas>"
)
set_tests_properties(pyadamas_suite PROPERTIES
  WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
  TIMEOUT 900
)

add_test(
  NAME pyadamas_opt_levels
  COMMAND "${BASH_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/opt_levels.sh"
          "${CMAKE_BINARY_DIR}" "$<TARGET_FILE:pyadamas>"
)
set_tests_properties(pyadamas_opt_levels PROPERTIES
  WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
  TIMEOUT 600
)

add_test(
  NAME pyadamas_cache_race
  COMMAND "${BASH_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/cache_race.sh"
          "${CMAKE_BINARY_DIR}" "$<TARGET_FILE:pyadamas>"
)
set_tests_properties(pyadamas_cache_race PROPERTIES
  WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
  RUN_SERIAL TRUE
  TIMEOUT 300
)

# SHA-256 的已知答案测试：锁的树哈希是信任根，算法错了「两次输出相同」查不出来。
add_executable(pyadamas_sha256_test tests/pkg/sha256_test.cpp src/driver/sha256.cpp)
target_include_directories(pyadamas_sha256_test PRIVATE src)
add_test(NAME pyadamas_pkg_sha256 COMMAND pyadamas_sha256_test)

# 0.873：M3 动态分派数据层单元测试（不依赖编译器生成代码）。
add_executable(dyn_meta_test
    ${CMAKE_SOURCE_DIR}/tests/runtime/dyn_meta_test.c
    ${CMAKE_BINARY_DIR}/rt_dyn.o)
target_include_directories(dyn_meta_test PRIVATE ${CMAKE_SOURCE_DIR}/runtime)
add_test(NAME pyadamas_dyn_meta COMMAND dyn_meta_test)

add_executable(nanbox_test
    ${CMAKE_SOURCE_DIR}/tests/runtime/nanbox_test.c
    ${CMAKE_BINARY_DIR}/rt.o)
target_include_directories(nanbox_test PRIVATE ${CMAKE_SOURCE_DIR}/runtime)
target_link_libraries(nanbox_test PRIVATE m pthread)
add_test(NAME pyadamas_nanbox COMMAND nanbox_test)

# R34：pa_list_self_suffix 的路径覆盖（hot/handoff/pool 满/边界）。
# lower 侧只对特定 IR 形态发该调用、handoff 冷路径在 pa 源码里难以构造，
# 因此直接对运行时函数做单元测试（链接完整 rt.o）。
add_executable(list_self_suffix_test
    ${CMAKE_SOURCE_DIR}/tests/runtime/list_self_suffix_test.c
    ${CMAKE_BINARY_DIR}/rt.o)
target_include_directories(list_self_suffix_test PRIVATE ${CMAKE_SOURCE_DIR}/runtime)
target_link_libraries(list_self_suffix_test PRIVATE m pthread)
add_test(NAME pyadamas_list_self_suffix COMMAND list_self_suffix_test)


# 包管理 P0（清单/锁/resolve/--locked/锁派生模块图）。失败时先看 tests/pkg/run.sh 的
# 检查名与命令回显；脚本自带临时工作区，不依赖仓库里的文件。
add_test(
  NAME pyadamas_pkg
  COMMAND "${BASH_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/pkg/run.sh"
          "${CMAKE_BINARY_DIR}" "$<TARGET_FILE:pyadamas>"
)
set_tests_properties(pyadamas_pkg PROPERTIES
  WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
  TIMEOUT 300
)

# 整程序产物缓存（0.478）：键必须覆盖全部链接输入——同输入 hit、任一项变化 miss。
# 脚本自带 PYADAMAS_CACHE_DIR 隔离，不碰仓库/用户的缓存。
add_test(
  NAME pyadamas_progcache
  COMMAND "${BASH_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/progcache.sh" "$<TARGET_FILE:pyadamas>"
)
set_tests_properties(pyadamas_progcache PROPERTIES
  WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
  TIMEOUT 300
)

# R22：rt_asan.o 已不随默认 all 构建产出，而 progcache 用例会执行 `build --asan`
# （链接 rt_asan.o）。用 ctest fixture 在它之前按需构建：target 已最新时是
# 一条 no-op（<0.1 s），干净构建目录下则自动补一次（R21 口径 ~66 CPU·s）。
add_test(
  NAME pyadamas_rt_asan_build
  COMMAND "${CMAKE_COMMAND}" --build "${CMAKE_BINARY_DIR}" --target pyadamas_rt_asan
)
set_tests_properties(pyadamas_rt_asan_build PROPERTIES
  FIXTURES_SETUP pyadamas_rt_asan
  TIMEOUT 300
)
set_tests_properties(pyadamas_progcache PROPERTIES
  FIXTURES_REQUIRED pyadamas_rt_asan
)

# 模块缓存路径键（R32 正确性 P0）：mod.o 内嵌源文件绝对路径（__file__ 全局 +
# `.Ldbfile`/`.file`/`.loc` 调试信息），同内容不同路径不能共用一份模块产物。
# 旧键只有「名字+版本+内容哈希」→ 先 build a/p.py 再 build b/p.py 时第二个程序
# 打印 a/p.py（PYADAMAS_NO_PROGCACHE=1 仍复现 = 模块缓存层缺口）。脚本自带
# PYADAMAS_CACHE_DIR 隔离，不碰仓库/用户的缓存。
add_test(
  NAME pyadamas_modcache_path
  COMMAND "${BASH_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/modcache_path.sh" "$<TARGET_FILE:pyadamas>"
)
set_tests_properties(pyadamas_modcache_path PROPERTIES
  WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
  TIMEOUT 300
)

# check --imports 的口径（0.486）：模块属性检查必须保持 opt-in（默认打开会因 stdlib
# 签名不全误杀真实代码：实测 20 个 CPython 标准库文件 12/20 → 5/20），同时
# --imports 下「模块没有这个属性」与 os.path 子模块链两条行为都要钉住。
add_test(
  NAME pyadamas_check_imports
  COMMAND "${BASH_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/check_imports.sh"
          "${CMAKE_BINARY_DIR}" "$<TARGET_FILE:pyadamas>"
)
add_test(
  NAME pyadamas_gc_conservative
  COMMAND "${BASH_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/gc_conservative.sh"
          "${CMAKE_BINARY_DIR}" "$<TARGET_FILE:pyadamas>"
)
set_tests_properties(pyadamas_gc_conservative PROPERTIES
  WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
  TIMEOUT 300
)

# 0.876：GC 策略开关（rc/rc+gen/rc+gen+incr[/thread]/off + 阈值覆盖）。
add_test(
  NAME pyadamas_gc_strategy
  COMMAND "${BASH_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/gc_strategy.sh"
          "${CMAKE_BINARY_DIR}" "$<TARGET_FILE:pyadamas>"
)
set_tests_properties(pyadamas_gc_strategy PROPERTIES
  WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
  TIMEOUT 300
)

set_tests_properties(pyadamas_check_imports PROPERTIES
  WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
  TIMEOUT 300
)

# traceback 行号（0.494）：未捕获异常的回溯必须给真实行号（以前是 line 0）。
# 回溯打在 stderr，tests/run 的 expect 只比 stdout，所以单独成一个脚本用例。
add_test(
  NAME pyadamas_traceback_lines
  COMMAND "${BASH_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/traceback_lines.sh"
          "${CMAKE_BINARY_DIR}" "$<TARGET_FILE:pyadamas>"
)
set_tests_properties(pyadamas_traceback_lines PROPERTIES
  WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
  TIMEOUT 300
)

add_custom_target(clean-modcache
  COMMAND ${CMAKE_COMMAND} -E remove_directory "${PYADAMAS_MODCACHE_DIR}"
  COMMENT "Removing pyadamas module cache"
)
