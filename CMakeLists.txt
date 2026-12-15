cmake_minimum_required(VERSION 3.28)
project(pyadamas LANGUAGES C)
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
if(CMAKE_SOURCE_DIR STREQUAL CMAKE_BINARY_DIR)
  message(FATAL_ERROR "Use an out-of-source build directory")
endif()
find_package(Python3 3.10 REQUIRED COMPONENTS Interpreter)
include(CTest)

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
  endif()
endif()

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

# The pinned seed is a native program; this project never enables CXX.
set(PYADAMAS_SEED_REVISION "R93" CACHE STRING "Pinned offline bootstrap revision")
set_property(CACHE PYADAMAS_SEED_REVISION PROPERTY STRINGS R93 R89)
if(PYADAMAS_SEED_REVISION STREQUAL "R93")
    set(seed_lock "${CMAKE_SOURCE_DIR}/bootstrap/seed.lock")
elseif(PYADAMAS_SEED_REVISION STREQUAL "R89")
    set(seed_lock "${CMAKE_SOURCE_DIR}/bootstrap/r89.lock")
else()
    message(FATAL_ERROR "PYADAMAS_SEED_REVISION must be R93 or R89")
endif()
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${seed_lock}")
set(PYADAMAS_SEED "" CACHE FILEPATH "Offline compiler override (must match the selected lock)")
if(PYADAMAS_SEED)
    set(seed_input "${PYADAMAS_SEED}")
else()
    file(STRINGS "${seed_lock}" seed_path REGEX "^seed_file=")
    string(REGEX REPLACE "^seed_file=" "" seed_path "${seed_path}")
    set(seed_input "${CMAKE_SOURCE_DIR}/bootstrap/${seed_path}")
endif()
file(GLOB_RECURSE compiler_sources CONFIGURE_DEPENDS "${CMAKE_SOURCE_DIR}/src/*.py")
set(bootstrap "${CMAKE_SOURCE_DIR}/bootstrap/build.py")
set(binary "${CMAKE_BINARY_DIR}/pyadamas")
option(PYADAMAS_SERIAL_BOOTSTRAP "Use the original whole-program reference build" OFF)
set(PYADAMAS_BOOTSTRAP_JOBS 0 CACHE STRING "Concurrent seed processes (0: automatic, max 19)")
set(bootstrap_deps ${compiler_sources} "${seed_input}" "${bootstrap}"
    bootstrap/_pa_jobs.cpya bootstrap/units.py bootstrap/parallel.py bootstrap/objects.py "${seed_lock}"
    tools/compiler_layout.py tools/selfhost_manifest.py tools/selfhost_splice.py)
set(bootstrap_cmd "${Python3_EXECUTABLE}" "${bootstrap}" --build-dir "${CMAKE_BINARY_DIR}"
    --seed-revision "${PYADAMAS_SEED_REVISION}" --seed "${seed_input}" --cc "${CMAKE_C_COMPILER}")
if(PYADAMAS_SERIAL_BOOTSTRAP)
    set(phase serial)
else()
    # The assembler needs the seed, not rt.o. Build C and bootstrap units in parallel.
    set(objects "${CMAKE_BINARY_DIR}/bootstrap/objects.json")
    # Let Ninja notice removed cache members, even if the manifest survived.
    set(unit_outputs "")
    foreach(i RANGE 0 18)
        string(CONCAT padded "00" "${i}")
        string(LENGTH "${padded}" width)
        math(EXPR first "${width} - 3")
        string(SUBSTRING "${padded}" ${first} 3 id)
        set(unit "${CMAKE_BINARY_DIR}/bootstrap/objects/unit-${id}")
        list(APPEND unit_outputs "${unit}/code.o" "${unit}/record.json" "${unit}/unit-${id}.py")
    endforeach()
    add_custom_command(
        OUTPUT "${objects}"
        BYPRODUCTS ${unit_outputs}
        COMMAND ${bootstrap_cmd} --phase objects --jobs "${PYADAMAS_BOOTSTRAP_JOBS}"
        DEPENDS ${bootstrap_deps}
        WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
        COMMENT "Compiling native bootstrap units"
        VERBATIM)
    set(bootstrap_deps "${objects}")
    set(phase link)
    # Give the longest task a head start instead of queueing behind all rt_*.o.
    add_custom_target(bootstrap_objects ALL DEPENDS "${objects}")
endif()

# Keep capacity for the compiler planner while the runtime objects are queued.
set_property(GLOBAL APPEND PROPERTY JOB_POOLS pyadamas_runtime=7)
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
    JOB_POOL pyadamas_runtime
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
# Optional GNU ld partial link: coalesce the read-only inputs once, not on
# every short program link. Keep normal section granularity for size builds.
option(PYADAMAS_COMPACT_RT "Merge runtime code and read-only sections for faster links" OFF)
set(_rt_script)
set(_rt_layout)
if(PYADAMAS_COMPACT_RT)
  set(_rt_script "${CMAKE_SOURCE_DIR}/bootstrap/compact_rt.ld")
  set(_rt_layout -T "${_rt_script}")
endif()
add_custom_command(
  OUTPUT "${PYADAMAS_RT_OBJ}"
  COMMAND ${CMAKE_LINKER} -r ${_rt_layout} -o "${PYADAMAS_RT_OBJ}" ${PYADAMAS_RT_OBJS}
  DEPENDS ${PYADAMAS_RT_OBJS} ${_rt_script}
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
if(PYADAMAS_RT_VARIANTS_ALL)
    add_custom_target(runtime_variants ALL DEPENDS pyadamas_rt_debug pyadamas_rt_asan)
endif()

add_custom_command(
    OUTPUT "${binary}"
    BYPRODUCTS "${CMAKE_BINARY_DIR}/bootstrap/build.json"
    COMMAND ${bootstrap_cmd} --phase "${phase}"
    DEPENDS ${bootstrap_deps} "${PYADAMAS_RT_OBJ}"
    WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
    COMMENT "Building native pyadamas (${phase})"
    VERBATIM)
add_custom_target(compiler ALL DEPENDS "${binary}")
install(PROGRAMS "${binary}" DESTINATION bin)
install(FILES "${PYADAMAS_RT_OBJ}" DESTINATION bin)
install(DIRECTORY stdlib DESTINATION lib/pyadamas PATTERN "__pycache__" EXCLUDE)
if(BUILD_TESTING)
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

    add_executable(pending_free_test tests/runtime/pending_free_test.c "${PYADAMAS_RT_OBJ}")
    target_include_directories(pending_free_test PRIVATE "${CMAKE_SOURCE_DIR}/runtime")
    target_link_libraries(pending_free_test PRIVATE m pthread)
    add_test(NAME pyadamas_pending_free COMMAND pending_free_test)
    set_tests_properties(pyadamas_pending_free PROPERTIES TIMEOUT 30)
    add_test(NAME pyadamas_value_and_handoff
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/test_p0_regressions.py" "${binary}")
    set_tests_properties(pyadamas_value_and_handoff PROPERTIES TIMEOUT 180)
    add_test(NAME pyadamas_register_liveness
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/test_register_liveness.py" "${binary}")
    set_tests_properties(pyadamas_register_liveness PROPERTIES TIMEOUT 180)
    add_test(NAME pyadamas_vector_paths
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/test_vector_paths.py" "${binary}")
    set_tests_properties(pyadamas_vector_paths PROPERTIES TIMEOUT 180)
    add_test(NAME pyadamas_application_paths
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/test_application_paths.py" "${binary}")
    set_tests_properties(pyadamas_application_paths PROPERTIES TIMEOUT 180)

    add_test(NAME pyadamas_compiler_smoke
        COMMAND "${binary}" run "${CMAKE_SOURCE_DIR}/tests/run/122_gen_throw.py")
    set_tests_properties(pyadamas_compiler_smoke PROPERTIES
        WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}")
    # Native smoke needs its executables, not the optional cross runtimes.
    add_custom_target(native_checks DEPENDS compiler dyn_meta_test nanbox_test list_self_suffix_test pending_free_test)
endif()

add_custom_target(clean-modcache
  COMMAND ${CMAKE_COMMAND} -E remove_directory "${PYADAMAS_MODCACHE_DIR}"
  COMMENT "Removing pyadamas module cache"
)
