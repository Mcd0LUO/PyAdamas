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
    if(NOT WIN32 AND EXISTS "${_pa_ccache_wrapper}")
      set(PYADAMAS_CCACHE_LAUNCHER "${_pa_ccache_wrapper}")
    endif()
    set(CMAKE_C_COMPILER_LAUNCHER "${PYADAMAS_CCACHE_LAUNCHER}")
  endif()
endif()

if(WIN32)
  set(PYADAMAS_DEFAULT_TARGET "x86_64-win64")
else()
  set(PYADAMAS_DEFAULT_TARGET "x86_64-sysv")
endif()
set(PYADAMAS_TARGET "${PYADAMAS_DEFAULT_TARGET}" CACHE STRING "Target ABI (x86_64-sysv or x86_64-win64)")
option(PYADAMAS_ALLOW_UNPINNED_SEED "Allow overriding PYADAMAS_SEED without matching seed.lock digest" OFF)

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
set(PYADAMAS_SEED_REVISION "current" CACHE STRING "Pinned offline bootstrap revision")
set_property(CACHE PYADAMAS_SEED_REVISION PROPERTY STRINGS current R89)
if(PYADAMAS_SEED_REVISION STREQUAL "current")
    set(seed_lock "${CMAKE_SOURCE_DIR}/bootstrap/seed.lock")
elseif(PYADAMAS_SEED_REVISION STREQUAL "R89")
    set(seed_lock "${CMAKE_SOURCE_DIR}/bootstrap/r89.lock")
else()
    message(FATAL_ERROR "PYADAMAS_SEED_REVISION must be current or R89")
endif()
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${seed_lock}")
set(PYADAMAS_SEED "" CACHE FILEPATH "Offline compiler override (must match the selected lock)")
if(PYADAMAS_SEED)
    set(seed_input "${PYADAMAS_SEED}")
else()
    if(WIN32 AND PYADAMAS_SEED_REVISION STREQUAL "current")
        file(STRINGS "${seed_lock}" seed_path REGEX "^win64_seed_file=")
        string(REGEX REPLACE "^win64_seed_file=" "" seed_path "${seed_path}")
    else()
        file(STRINGS "${seed_lock}" seed_path REGEX "^seed_file=")
        string(REGEX REPLACE "^seed_file=" "" seed_path "${seed_path}")
    endif()
    set(seed_input "${CMAKE_SOURCE_DIR}/bootstrap/${seed_path}")
endif()
file(GLOB_RECURSE compiler_sources CONFIGURE_DEPENDS "${CMAKE_SOURCE_DIR}/src/*.py")
set(bootstrap "${CMAKE_SOURCE_DIR}/bootstrap/build.py")
if(PYADAMAS_TARGET STREQUAL "x86_64-win64" OR PYADAMAS_TARGET STREQUAL "win64")
    set(_pa_target_win64 TRUE)
    set(binary "${CMAKE_BINARY_DIR}/pyadamas.exe")
else()
    set(_pa_target_win64 FALSE)
    set(binary "${CMAKE_BINARY_DIR}/pyadamas")
endif()
option(PYADAMAS_SERIAL_BOOTSTRAP "Use the original whole-program reference build" OFF)
set(PYADAMAS_BOOTSTRAP_JOBS 0 CACHE STRING "Concurrent seed processes (0: automatic, max 22)")
set(bootstrap_deps ${compiler_sources} "${bootstrap}"
    bootstrap/_pa_jobs.cpya bootstrap/pa_jobs_win.c bootstrap/units.py bootstrap/parallel.py bootstrap/objects.py "${seed_lock}"
    bootstrap/module_graph.py bootstrap/interfaces.py
    tools/compiler_layout.py tools/selfhost_manifest.py tools/selfhost_splice.py)
if(EXISTS "${seed_input}")
    list(APPEND bootstrap_deps "${seed_input}")
endif()
set(_pa_bootstrap_cc "${CMAKE_C_COMPILER}")
if(_pa_target_win64 AND NOT WIN32)
    find_program(PYADAMAS_WIN64_CC NAMES x86_64-w64-mingw32-gcc REQUIRED)
    set(_pa_bootstrap_cc "${PYADAMAS_WIN64_CC}")
endif()
set(bootstrap_cmd "${Python3_EXECUTABLE}" "${bootstrap}" --build-dir "${CMAKE_BINARY_DIR}"
    --seed-revision "${PYADAMAS_SEED_REVISION}" --seed "${seed_input}" --target "${PYADAMAS_TARGET}" --cc "${_pa_bootstrap_cc}")
if(PYADAMAS_ALLOW_UNPINNED_SEED)
    list(APPEND bootstrap_cmd --allow-unpinned-seed)
endif()
set(_pa_enable_compiler TRUE)
if(WIN32 AND NOT PYADAMAS_SEED AND NOT PYADAMAS_SEED_REVISION STREQUAL "current")
    if(EXISTS "${CMAKE_BINARY_DIR}/pyadamas-seed.exe")
        set(seed_input "${CMAKE_BINARY_DIR}/pyadamas-seed.exe")
        set(bootstrap_cmd "${Python3_EXECUTABLE}" "${bootstrap}" --build-dir "${CMAKE_BINARY_DIR}"
            --seed-revision "${PYADAMAS_SEED_REVISION}" --seed "${seed_input}" --target "${PYADAMAS_TARGET}" --cc "${CMAKE_C_COMPILER}" --allow-unpinned-seed)
    else()
        set(_pa_enable_compiler FALSE)
        message(WARNING "WIN32 native compiler build requires -DPYADAMAS_SEED=<path-to-pyadamas.exe> or ${CMAKE_BINARY_DIR}/pyadamas-seed.exe when PYADAMAS_SEED_REVISION=${PYADAMAS_SEED_REVISION}; runtime targets remain enabled.")
    endif()
endif()
if(_pa_enable_compiler AND PYADAMAS_SERIAL_BOOTSTRAP)
    set(phase serial)
elseif(_pa_enable_compiler)
    # The assembler needs the seed, not rt.o. Build C and bootstrap units in parallel.
    set(objects "${CMAKE_BINARY_DIR}/bootstrap/objects.json")
    # Let Ninja notice removed cache members, even if the manifest survived.
    set(unit_outputs "")
    # Keep in sync with bootstrap/units.py::DEFAULT_SHARDS.
    foreach(i RANGE 0 21)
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
cmake_host_system_information(RESULT _pa_logical_cores QUERY NUMBER_OF_LOGICAL_CORES)
if(NOT _pa_logical_cores OR _pa_logical_cores LESS 1)
  set(_pa_logical_cores 8)
endif()
math(EXPR _pa_rt_pool "${_pa_logical_cores} / 2")
if(_pa_rt_pool LESS 7)
  set(_pa_rt_pool 7)
elseif(_pa_rt_pool GREATER 16)
  set(_pa_rt_pool 16)
endif()
set_property(GLOBAL APPEND PROPERTY JOB_POOLS pyadamas_runtime=${_pa_rt_pool})
set(PYADAMAS_RT_PARTS core exc eh gen async task fd agen str list dict slice class math complex buffer format file random os subprocess time stdlib json re functools datetime deque hash debug personality diag cffi vthread any lang big del templ net dyn)
set(PYADAMAS_RT_LAUNCHER "")
if(CMAKE_C_COMPILER_LAUNCHER)
  set(PYADAMAS_RT_LAUNCHER ${CMAKE_C_COMPILER_LAUNCHER})
endif()
if(NOT WIN32)
set(PYADAMAS_RT_TLS "-ftls-model=local-exec")
set(PYADAMAS_RT_OBJS "")
foreach(part ${PYADAMAS_RT_PARTS})
  set(rt_obj "${CMAKE_BINARY_DIR}/rt_${part}.o")
  set(rt_fp "")
  set(rt_fortify "")
  if(part STREQUAL "exc")
    set(rt_fortify "-U_FORTIFY_SOURCE;-D_FORTIFY_SOURCE=0")
  endif()
  add_custom_command(
    OUTPUT "${rt_obj}"
    JOB_POOL pyadamas_runtime
    COMMAND ${PYADAMAS_RT_LAUNCHER} ${CMAKE_C_COMPILER} -std=gnu11 -O2 -ffp-contract=off -Wall -Wextra ${PYADAMAS_RT_WERROR} ${rt_fp}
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
endif()

# Optional Linux AArch64 scalar profile. Never substitute host rt.o.
find_program(PYADAMAS_ARM64_CC NAMES aarch64-linux-gnu-gcc)
if(PYADAMAS_ARM64_CC)
  set(_pa_arm64_rt "${CMAKE_BINARY_DIR}/rt_arm64.o")
  add_custom_command(OUTPUT "${_pa_arm64_rt}"
    COMMAND "${PYADAMAS_ARM64_CC}" -std=c11 -O2 -Wall -Wextra ${PYADAMAS_RT_WERROR}
            -c "${CMAKE_SOURCE_DIR}/runtime/arm64/scalar.c" -o "${_pa_arm64_rt}"
    DEPENDS "${CMAKE_SOURCE_DIR}/runtime/arm64/scalar.c" VERBATIM)
  add_custom_target(pyadamas_rt_arm64 DEPENDS "${_pa_arm64_rt}")
  install(FILES "${_pa_arm64_rt}" DESTINATION bin OPTIONAL)
endif()

# ── Win64 最小运行期（0.739）─────────────────────────────────────────
# 有 mingw 交叉工具链时构建 rt_win_min.o（hello-world 级：打印/静态字符串/
# 空 RC/GC 生命周期），供 `--target=win64` 链接 .exe。缺工具链时该目标不存在，
# 编译器在链接时会给出明确错误（见 driver/build.cpp）。
if(WIN32)
  set(PYADAMAS_WIN64_CC "${CMAKE_C_COMPILER}")
else()
  find_program(PYADAMAS_WIN64_CC NAMES x86_64-w64-mingw32-gcc)
endif()
if(PYADAMAS_WIN64_CC)
  set(PYADAMAS_RT_WIN_MIN_OBJ "${CMAKE_BINARY_DIR}/rt_win_min.o")
  add_custom_command(
    OUTPUT "${PYADAMAS_RT_WIN_MIN_OBJ}"
    JOB_POOL pyadamas_runtime
    COMMAND ${PYADAMAS_RT_LAUNCHER} "${PYADAMAS_WIN64_CC}" -std=c11 -O2 -ffp-contract=off -Wall -Wextra ${PYADAMAS_RT_WERROR}
            -c "${CMAKE_SOURCE_DIR}/runtime/win_min/rt_win_min.c"
            -o "${PYADAMAS_RT_WIN_MIN_OBJ}"
    DEPENDS "${CMAKE_SOURCE_DIR}/runtime/win_min/rt_win_min.c"
    COMMENT "Building pyadamas win64 minimal runtime"
    VERBATIM)
  if(_pa_target_win64)
    add_custom_target(pyadamas_rt_win_min ALL DEPENDS "${PYADAMAS_RT_WIN_MIN_OBJ}")
  else()
    add_custom_target(pyadamas_rt_win_min DEPENDS "${PYADAMAS_RT_WIN_MIN_OBJ}")
  endif()
  set(PYADAMAS_RT_WIN64_FULL_OBJ "${CMAKE_BINARY_DIR}/rt_win64_full.a")
  file(GLOB _pa_rt_win_srcs CONFIGURE_DEPENDS "${CMAKE_SOURCE_DIR}/runtime/*.c")
  file(GLOB _pa_rt_win_shim_srcs CONFIGURE_DEPENDS
       "${CMAKE_SOURCE_DIR}/runtime/win_shim/*.c"
       "${CMAKE_SOURCE_DIR}/runtime/win_shim/*.h"
       "${CMAKE_SOURCE_DIR}/runtime/win_shim/*/*.h")
  if(WIN32)
    set(_pa_win_rt_dir "${CMAKE_BINARY_DIR}/win64_rt")
    file(MAKE_DIRECTORY "${_pa_win_rt_dir}")
    set(_pa_win_rt_objs "")
    set(_pa_win_c_inputs ${_pa_rt_win_srcs} "${CMAKE_SOURCE_DIR}/runtime/win_shim/win_shim.c")
    foreach(_wsrc ${_pa_win_c_inputs})
      get_filename_component(_wbase "${_wsrc}" NAME_WE)
      set(_wobj "${_pa_win_rt_dir}/${_wbase}.o")
      set(_wextra "")
      if(_wbase STREQUAL "rt_exc")
        set(_wextra "-U_FORTIFY_SOURCE;-D_FORTIFY_SOURCE=0")
      endif()
      add_custom_command(
        OUTPUT "${_wobj}"
        JOB_POOL pyadamas_runtime
        COMMAND ${PYADAMAS_RT_LAUNCHER} "${PYADAMAS_WIN64_CC}" -std=c11 -O2 -ffp-contract=off -Wall -Wextra ${PYADAMAS_RT_WERROR}
                -mstackrealign -ffunction-sections -fdata-sections ${_wextra}
                -I "${CMAKE_SOURCE_DIR}/runtime" -I "${CMAKE_SOURCE_DIR}/runtime/win_shim"
                -c "${_wsrc}" -o "${_wobj}"
        DEPENDS "${_wsrc}" "${CMAKE_SOURCE_DIR}/runtime/rt_internal.h" ${_pa_rt_win_shim_srcs}
        COMMENT "Building win64 runtime ${_wbase}.o"
        VERBATIM)
      list(APPEND _pa_win_rt_objs "${_wobj}")
    endforeach()
    add_custom_command(
      OUTPUT "${PYADAMAS_RT_WIN64_FULL_OBJ}"
      COMMAND "${CMAKE_COMMAND}" -E rm -f "${PYADAMAS_RT_WIN64_FULL_OBJ}"
      COMMAND "${CMAKE_AR}" rcs "${PYADAMAS_RT_WIN64_FULL_OBJ}" ${_pa_win_rt_objs}
      DEPENDS ${_pa_win_rt_objs}
      COMMENT "Archiving pyadamas win64 full runtime library"
      VERBATIM)
    # Pre-TLS pinned Win64 seed emits plain RIP-relative accesses for PA_MT_TLS symbols;
    # keep a companion non-TLS archive strictly for linking that seed until it is refreshed.
    set(PYADAMAS_RT_WIN64_SEED_OBJ "${CMAKE_BINARY_DIR}/rt_win64_seed.a")
    set(_pa_win_seed_rt_dir "${CMAKE_BINARY_DIR}/win64_rt_nontls")
    file(MAKE_DIRECTORY "${_pa_win_seed_rt_dir}")
    set(_pa_win_seed_rt_objs "")
    foreach(_wsrc ${_pa_win_c_inputs})
      get_filename_component(_wbase "${_wsrc}" NAME_WE)
      set(_wobj "${_pa_win_seed_rt_dir}/${_wbase}.o")
      set(_wextra "")
      if(_wbase STREQUAL "rt_exc")
        set(_wextra "-U_FORTIFY_SOURCE;-D_FORTIFY_SOURCE=0")
      endif()
      add_custom_command(
        OUTPUT "${_wobj}"
        JOB_POOL pyadamas_runtime
        COMMAND ${PYADAMAS_RT_LAUNCHER} "${PYADAMAS_WIN64_CC}" -std=c11 -O2 -ffp-contract=off -Wall -Wextra ${PYADAMAS_RT_WERROR}
                -DPA_MT_TLS= -mstackrealign -ffunction-sections -fdata-sections ${_wextra}
                -I "${CMAKE_SOURCE_DIR}/runtime" -I "${CMAKE_SOURCE_DIR}/runtime/win_shim"
                -c "${_wsrc}" -o "${_wobj}"
        DEPENDS "${_wsrc}" "${CMAKE_SOURCE_DIR}/runtime/rt_internal.h" ${_pa_rt_win_shim_srcs}
        COMMENT "Building win64 pre-TLS seed runtime ${_wbase}.o"
        VERBATIM)
      list(APPEND _pa_win_seed_rt_objs "${_wobj}")
    endforeach()
    add_custom_command(
      OUTPUT "${PYADAMAS_RT_WIN64_SEED_OBJ}"
      COMMAND "${CMAKE_COMMAND}" -E rm -f "${PYADAMAS_RT_WIN64_SEED_OBJ}"
      COMMAND "${CMAKE_AR}" rcs "${PYADAMAS_RT_WIN64_SEED_OBJ}" ${_pa_win_seed_rt_objs}
      DEPENDS ${_pa_win_seed_rt_objs}
      COMMENT "Archiving pyadamas win64 pre-TLS seed runtime library"
      VERBATIM)
  else()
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
    if(_pa_target_win64)
      set(PYADAMAS_RT_WIN64_SEED_OBJ "${CMAKE_BINARY_DIR}/rt_win64_seed.a")
      add_custom_command(
        OUTPUT "${PYADAMAS_RT_WIN64_SEED_OBJ}"
        COMMAND "${CMAKE_COMMAND}" -E env WIN64_SEED_RT=1 CC=${PYADAMAS_WIN64_CC}
                SRC_DIR=${CMAKE_SOURCE_DIR}/runtime OBJ_DIR=${CMAKE_BINARY_DIR}/win64_rt_nontls
                OUT=${PYADAMAS_RT_WIN64_SEED_OBJ} AR=${CMAKE_AR}
                bash ${CMAKE_SOURCE_DIR}/tools/build_win64_rt.sh
        DEPENDS ${_pa_rt_win_srcs} ${_pa_rt_win_shim_srcs} "${CMAKE_SOURCE_DIR}/tools/build_win64_rt.sh"
        COMMENT "Building Win64 seed runtime for cross-bootstrap" VERBATIM)
    endif()
  endif()
  set(_pa_win64_rt_depends "${PYADAMAS_RT_WIN64_FULL_OBJ}")
  if(PYADAMAS_RT_WIN64_SEED_OBJ)
    list(APPEND _pa_win64_rt_depends "${PYADAMAS_RT_WIN64_SEED_OBJ}")
  endif()
  if(_pa_target_win64)
    add_custom_target(pyadamas_rt_win64 ALL DEPENDS ${_pa_win64_rt_depends})
  else()
    add_custom_target(pyadamas_rt_win64 DEPENDS ${_pa_win64_rt_depends})
  endif()
endif()
if(NOT WIN32)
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
    COMMAND ${PYADAMAS_RT_LAUNCHER} ${CMAKE_C_COMPILER} -std=gnu11 -O1 -ffp-contract=off -g -fsanitize=address -fno-omit-frame-pointer -mstackrealign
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
    COMMAND ${PYADAMAS_RT_LAUNCHER} ${CMAKE_C_COMPILER} -std=gnu11 -O2 -ffp-contract=off -g -DPYADAMAS_ALLOC_DEBUG=1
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
endif()

if(_pa_target_win64)
  set(_pa_compiler_rt_dep ${_pa_win64_rt_depends})
else()
  set(_pa_compiler_rt_dep "${PYADAMAS_RT_OBJ}")
endif()
if(_pa_enable_compiler)
add_custom_command(
    OUTPUT "${binary}"
    BYPRODUCTS "${CMAKE_BINARY_DIR}/bootstrap/build.json"
    COMMAND ${bootstrap_cmd} --phase "${phase}"
    DEPENDS ${bootstrap_deps} ${_pa_compiler_rt_dep}
    WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
    COMMENT "Building native pyadamas (${phase})"
    VERBATIM)
add_custom_target(compiler ALL DEPENDS "${binary}")
install(PROGRAMS "${binary}" DESTINATION bin)
endif()
if(NOT WIN32)
install(FILES "${PYADAMAS_RT_OBJ}" DESTINATION bin)
endif()
if(PYADAMAS_WIN64_CC)
  if(_pa_target_win64)
    install(FILES "${PYADAMAS_RT_WIN64_FULL_OBJ}" DESTINATION bin)
  else()
    install(FILES "${PYADAMAS_RT_WIN64_FULL_OBJ}" DESTINATION bin OPTIONAL)
  endif()
endif()
install(DIRECTORY stdlib DESTINATION lib/pyadamas PATTERN "__pycache__" EXCLUDE)
if(BUILD_TESTING)
    if(WIN32)
        add_executable(dyn_meta_test
            ${CMAKE_SOURCE_DIR}/tests/runtime/dyn_meta_test.c
            ${CMAKE_BINARY_DIR}/win64_rt/rt_dyn.o)
        target_include_directories(dyn_meta_test PRIVATE ${CMAKE_SOURCE_DIR}/runtime ${CMAKE_SOURCE_DIR}/runtime/win_shim)
        add_test(NAME pyadamas_dyn_meta COMMAND dyn_meta_test)

        add_executable(nanbox_test
            ${CMAKE_SOURCE_DIR}/tests/runtime/nanbox_test.c)
        add_dependencies(nanbox_test pyadamas_rt_win64)
        target_include_directories(nanbox_test PRIVATE ${CMAKE_SOURCE_DIR}/runtime ${CMAKE_SOURCE_DIR}/runtime/win_shim)
        target_link_options(nanbox_test PRIVATE "-Wl,-u,pa_win32_init")
        target_link_libraries(nanbox_test PRIVATE "${PYADAMAS_RT_WIN64_FULL_OBJ}" ws2_32 advapi32)
        add_test(NAME pyadamas_nanbox COMMAND nanbox_test)

        add_executable(list_self_suffix_test
            ${CMAKE_SOURCE_DIR}/tests/runtime/list_self_suffix_test.c)
        add_dependencies(list_self_suffix_test pyadamas_rt_win64)
        target_include_directories(list_self_suffix_test PRIVATE ${CMAKE_SOURCE_DIR}/runtime ${CMAKE_SOURCE_DIR}/runtime/win_shim)
        target_link_options(list_self_suffix_test PRIVATE "-Wl,-u,pa_win32_init")
        target_link_libraries(list_self_suffix_test PRIVATE "${PYADAMAS_RT_WIN64_FULL_OBJ}" ws2_32 advapi32)
        add_test(NAME pyadamas_list_self_suffix COMMAND list_self_suffix_test)

        add_executable(pending_free_test tests/runtime/pending_free_test.c)
        add_dependencies(pending_free_test pyadamas_rt_win64)
        target_include_directories(pending_free_test PRIVATE "${CMAKE_SOURCE_DIR}/runtime" "${CMAKE_SOURCE_DIR}/runtime/win_shim")
        target_link_options(pending_free_test PRIVATE "-Wl,-u,pa_win32_init")
        target_link_libraries(pending_free_test PRIVATE "${PYADAMAS_RT_WIN64_FULL_OBJ}" ws2_32 advapi32 pthread)
        add_test(NAME pyadamas_pending_free COMMAND pending_free_test)
        set_tests_properties(pyadamas_pending_free PROPERTIES TIMEOUT 30)
    else()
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
    endif()
    if(_pa_enable_compiler)
        add_test(NAME pyadamas_compiler_smoke
            COMMAND "${binary}" run "${CMAKE_SOURCE_DIR}/tests/run/122_gen_throw.py")
        set_tests_properties(pyadamas_compiler_smoke PROPERTIES
            WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}")
        add_test(NAME pyadamas_value_and_handoff
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/test_p0_regressions.py" "${binary}")
        add_test(NAME pyadamas_register_liveness
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/test_register_liveness.py" "${binary}")
        if(WIN32)
            # 交叉平台上 Windows CPython 管道 stdout 带 CRLF，脚本内已归一化；宿主负载下编译耗时给足余量。
            # P0 已迁入 tests/table/manifest.json（tools/table_suite.py 驱动，默认 min(8, CPU) 并发）：
            # 368 个 case/档本机 CTest 实测 73.90s（此前串行 64 项 595.906s）；保留 900s 留出宿主负载余量。
            set_tests_properties(pyadamas_value_and_handoff PROPERTIES TIMEOUT 900)
            set_tests_properties(pyadamas_register_liveness PROPERTIES TIMEOUT 180)
        else()
            set_tests_properties(pyadamas_value_and_handoff PROPERTIES TIMEOUT 180)
            set_tests_properties(pyadamas_register_liveness PROPERTIES TIMEOUT 180)
            # 以下两项断言 SysV/AT&T 汇编文本标签（.Lstream_pack_/.Lchar_run_/imulq .Ldivm_ 等），仅 Linux 挂载。
            add_test(NAME pyadamas_vector_paths
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/test_vector_paths.py" "${binary}")
            set_tests_properties(pyadamas_vector_paths PROPERTIES TIMEOUT 180)
            add_test(NAME pyadamas_application_paths
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/test_application_paths.py" "${binary}")
            set_tests_properties(pyadamas_application_paths PROPERTIES TIMEOUT 180)
        endif()
    endif()
    if(_pa_enable_compiler)
        add_custom_target(native_checks DEPENDS compiler dyn_meta_test nanbox_test list_self_suffix_test pending_free_test)
    else()
        add_custom_target(native_checks DEPENDS dyn_meta_test nanbox_test list_self_suffix_test pending_free_test)
    endif()
endif()

add_custom_target(clean-modcache
  COMMAND ${CMAKE_COMMAND} -E remove_directory "${PYADAMAS_MODCACHE_DIR}"
  COMMENT "Removing pyadamas module cache"
)
