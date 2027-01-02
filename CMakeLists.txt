cmake_minimum_required(VERSION 3.28)
project(pyadamas LANGUAGES C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

# Reproducible artifacts: strip checkout paths and ELF build-ids so identical
# sources produce identical bytes from any directory or host.
set(PYADAMAS_REPRO_FLAGS
  "-ffile-prefix-map=${CMAKE_SOURCE_DIR}=."
  "-fmacro-prefix-map=${CMAKE_SOURCE_DIR}=."
  "-fdebug-prefix-map=${CMAKE_SOURCE_DIR}=.")
add_compile_options(${PYADAMAS_REPRO_FLAGS})
if(NOT WIN32 AND NOT APPLE)
  add_link_options(-Wl,--build-id=none)
endif()

if(CMAKE_SOURCE_DIR STREQUAL CMAKE_BINARY_DIR)
  message(FATAL_ERROR "Use an out-of-source build directory")
endif()

find_package(Python3 3.10 REQUIRED COMPONENTS Interpreter)
include(CTest)

# ── Options & compiler launcher ──────────────────────────────────────────────
option(PYADAMAS_USE_CCACHE "Use ccache to speed up repeated C builds" ON)
option(PYADAMAS_WERROR "Treat C warnings as errors" ON)
option(PYADAMAS_ALLOW_UNPINNED_SEED "Allow PYADAMAS_SEED without matching seed.lock digest" OFF)
option(PYADAMAS_SERIAL_BOOTSTRAP "Use the whole-program serial bootstrap build" OFF)

set(PYADAMAS_BOOTSTRAP_JOBS 0 CACHE STRING "Concurrent seed processes (0: auto, max 22)")
set(PYADAMAS_SEED_REVISION "current" CACHE STRING "Pinned offline bootstrap revision")
set_property(CACHE PYADAMAS_SEED_REVISION PROPERTY STRINGS current)
set(PYADAMAS_SEED "" CACHE FILEPATH "Offline compiler override (must match seed.lock)")

if(NOT PYADAMAS_SEED_REVISION STREQUAL "current")
  message(FATAL_ERROR "PYADAMAS_SEED_REVISION must be current")
endif()

if(WIN32)
  set(PYADAMAS_DEFAULT_TARGET "x86_64-win64")
else()
  set(PYADAMAS_DEFAULT_TARGET "x86_64-sysv")
endif()
set(PYADAMAS_TARGET "${PYADAMAS_DEFAULT_TARGET}" CACHE STRING "Target ABI (x86_64-sysv or x86_64-win64)")

if(PYADAMAS_TARGET STREQUAL "x86_64-win64" OR PYADAMAS_TARGET STREQUAL "win64")
  set(_pa_target_win64 TRUE)
  set(PYADAMAS_BINARY "${CMAKE_BINARY_DIR}/pyadamas.exe")
else()
  set(_pa_target_win64 FALSE)
  set(PYADAMAS_BINARY "${CMAKE_BINARY_DIR}/pyadamas")
endif()

if(PYADAMAS_USE_CCACHE)
  find_program(PYADAMAS_CCACHE_EXECUTABLE ccache)
  if(PYADAMAS_CCACHE_EXECUTABLE)
    set(_pa_ccache_launcher "${PYADAMAS_CCACHE_EXECUTABLE}")
    set(_pa_ccache_wrapper "${CMAKE_CURRENT_SOURCE_DIR}/tools/ccache_wrapper.sh")
    if(NOT WIN32 AND EXISTS "${_pa_ccache_wrapper}")
      set(_pa_ccache_launcher "${_pa_ccache_wrapper}")
    endif()
    set(CMAKE_C_COMPILER_LAUNCHER "${_pa_ccache_launcher}")
  endif()
endif()

set(PYADAMAS_RT_LAUNCHER "")
if(CMAKE_C_COMPILER_LAUNCHER)
  set(PYADAMAS_RT_LAUNCHER ${CMAKE_C_COMPILER_LAUNCHER})
endif()

set(PYADAMAS_RUNTIME_WARNINGS -Wall -Wextra)
if(PYADAMAS_WERROR)
  list(APPEND PYADAMAS_RUNTIME_WARNINGS -Werror)
endif()

set(PYADAMAS_RT_OBJ "${CMAKE_BINARY_DIR}/rt.o")
set(PYADAMAS_MODCACHE_DIR "${CMAKE_BINARY_DIR}/modcache")

# ── Runtime object pool & helpers ────────────────────────────────────────────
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

# Keep on one line: parsed by bootstrap/runtime_selfhost.py, tests/check_size.sh, and tools/tsan_build.sh.
set(PYADAMAS_RT_PARTS core_gc_stats rc gc eh subprocess subprocess_posix subprocess_win personality cffi vthread vthread_switch net net_win)

function(pa_runtime_object compiler src obj)
  add_custom_command(
    OUTPUT "${obj}"
    JOB_POOL pyadamas_runtime
    COMMAND ${PYADAMAS_RT_LAUNCHER} "${compiler}" ${ARGN}
            ${PYADAMAS_REPRO_FLAGS}
            -ffp-contract=off -ffunction-sections -fdata-sections
            ${PYADAMAS_RUNTIME_WARNINGS}
            -I "${CMAKE_SOURCE_DIR}/runtime"
            -MMD -MF "${obj}.d" -MQ "${obj}" -c "${src}" -o "${obj}"
    DEPFILE "${obj}.d"
    DEPENDS "${src}"
    VERBATIM)
endfunction()

function(pa_runtime_parts out prefix)
  set(objects)
  foreach(part IN LISTS PYADAMAS_RT_PARTS)
    set(obj "${CMAKE_BINARY_DIR}/rt_${prefix}${part}.o")
    pa_runtime_object("${CMAKE_C_COMPILER}" "${CMAKE_SOURCE_DIR}/runtime/rt_${part}.c"
                      "${obj}" -std=gnu11 ${ARGN})
    list(APPEND objects "${obj}")
  endforeach()
  set(${out} "${objects}" PARENT_SCOPE)
endfunction()

# ── Runtime targets ──────────────────────────────────────────────────────────
if(NOT _pa_target_win64)
  pa_runtime_parts(PYADAMAS_RT_OBJS "" -O2 -ftls-model=local-exec)
  file(GLOB _pa_selfhost_bridges CONFIGURE_DEPENDS "${CMAKE_SOURCE_DIR}/bootstrap/runtime_selfhost*.c")
  file(GLOB _pa_selfhost_kernels CONFIGURE_DEPENDS "${CMAKE_SOURCE_DIR}/runtime/selfhost/*.py")
  add_custom_command(
    OUTPUT "${PYADAMAS_RT_OBJ}"
    COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_SOURCE_DIR}/bootstrap/runtime_selfhost_build.py"
            --build-dir "${CMAKE_BINARY_DIR}" --output "${PYADAMAS_RT_OBJ}"
    DEPENDS ${PYADAMAS_RT_OBJS}
            ${_pa_selfhost_bridges} ${_pa_selfhost_kernels}
            "${CMAKE_SOURCE_DIR}/runtime/selfhost/rt_abi.cpya"
            "${CMAKE_SOURCE_DIR}/bootstrap/runtime_selfhost.py"
            "${CMAKE_SOURCE_DIR}/bootstrap/runtime_selfhost_modules.py"
            "${CMAKE_SOURCE_DIR}/bootstrap/runtime_selfhost_build.py"
            "${CMAKE_SOURCE_DIR}/bootstrap/seed.lock"
    COMMENT "Building self-hosted pyadamas runtime rt.o"
    VERBATIM)
  add_custom_target(pyadamas_rt ALL DEPENDS "${PYADAMAS_RT_OBJ}")
  install(FILES "${PYADAMAS_RT_OBJ}" DESTINATION bin)

  set(PYADAMAS_RT_ASAN_OBJ "${CMAKE_BINARY_DIR}/rt_asan.o")
  pa_runtime_parts(PYADAMAS_RT_ASAN_OBJS "asan_" -O1 -g -fsanitize=address
                   -fno-omit-frame-pointer -mstackrealign
                   $<$<STREQUAL:${CMAKE_C_COMPILER_ID},GNU>:-Wno-clobbered>)
  add_custom_command(
    OUTPUT "${PYADAMAS_RT_ASAN_OBJ}"
    COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_SOURCE_DIR}/bootstrap/runtime_selfhost_build.py"
            --build-dir "${CMAKE_BINARY_DIR}" --output "${PYADAMAS_RT_ASAN_OBJ}"
            --prefix "asan_" --asan
    DEPENDS ${PYADAMAS_RT_ASAN_OBJS}
            ${_pa_selfhost_bridges} ${_pa_selfhost_kernels}
            "${CMAKE_SOURCE_DIR}/runtime/selfhost/rt_abi.cpya"
            "${CMAKE_SOURCE_DIR}/bootstrap/runtime_selfhost.py"
            "${CMAKE_SOURCE_DIR}/bootstrap/runtime_selfhost_modules.py"
            "${CMAKE_SOURCE_DIR}/bootstrap/runtime_selfhost_build.py"
            "${CMAKE_SOURCE_DIR}/bootstrap/seed.lock"
    COMMENT "Building self-hosted ASan runtime rt_asan.o"
    VERBATIM)
  add_custom_target(pyadamas_rt_asan DEPENDS "${PYADAMAS_RT_ASAN_OBJ}")
endif()

# Optional Linux AArch64 scalar profile. Never substitute host rt.o.
find_program(PYADAMAS_ARM64_CC NAMES aarch64-linux-gnu-gcc)
if(PYADAMAS_ARM64_CC)
  set(_pa_arm64_rt "${CMAKE_BINARY_DIR}/rt_arm64.o")
  add_custom_command(
    OUTPUT "${_pa_arm64_rt}"
    COMMAND "${PYADAMAS_ARM64_CC}" -std=c11 -O2 ${PYADAMAS_REPRO_FLAGS} ${PYADAMAS_RUNTIME_WARNINGS}
            -c "${CMAKE_SOURCE_DIR}/runtime/arm64/scalar.c" -o "${_pa_arm64_rt}"
    DEPENDS "${CMAKE_SOURCE_DIR}/runtime/arm64/scalar.c"
    VERBATIM)
  add_custom_target(pyadamas_rt_arm64 DEPENDS "${_pa_arm64_rt}")
  install(FILES "${_pa_arm64_rt}" DESTINATION bin OPTIONAL)
endif()

# Optional minimal Win64 runtime (hello-world level; full Win64 C runtime is retired).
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
    COMMAND ${PYADAMAS_RT_LAUNCHER} "${PYADAMAS_WIN64_CC}" -std=c11 -O2 -ffp-contract=off
            ${PYADAMAS_REPRO_FLAGS}
            ${PYADAMAS_RUNTIME_WARNINGS}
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
endif()

# Full self-hosted Win64 runtime archive (rt_win64_full.a): the 13 shared C parts,
# the Win64-only C units (CRT init, legacy ABI bridge, win_shim, posix_compat), and
# the self-hosted bridges/kernels/modules compiled to COFF by
# bootstrap/runtime_selfhost_win64_build.py. Same source and layout contract as the
# Linux rt.o; only the target-specific post-processing differs.
if(_pa_target_win64)
  file(GLOB _pa_selfhost_bridges CONFIGURE_DEPENDS "${CMAKE_SOURCE_DIR}/bootstrap/runtime_selfhost*.c")
  file(GLOB _pa_selfhost_kernels CONFIGURE_DEPENDS "${CMAKE_SOURCE_DIR}/runtime/selfhost/*.py")
  set(_pa_win_rt_cc "${PYADAMAS_WIN64_CC}")
  set(_pa_win_rt_extra_flags)
  if(NOT WIN32)
    set(_pa_tls_probe "${CMAKE_BINARY_DIR}/pa_tls_probe.c")
    file(WRITE "${_pa_tls_probe}" "__thread int pa_probe; int get(void) { return pa_probe; }\n")
    execute_process(
      COMMAND "${PYADAMAS_WIN64_CC}" -S -o - "${_pa_tls_probe}"
      OUTPUT_VARIABLE _pa_tls_asm
      ERROR_QUIET)
    if(_pa_tls_asm MATCHES "emutls")
      find_program(PYADAMAS_WIN64_CLANG NAMES clang REQUIRED)
      set(_pa_win_rt_cc "${PYADAMAS_WIN64_CLANG}")
      set(_pa_win_rt_extra_flags --target=x86_64-w64-windows-gnu -fno-emulated-tls
                                 -Wno-ignored-attributes -Wno-unknown-attributes)
    endif()
  endif()
  set(_pa_win_rt_objs)
  foreach(part IN LISTS PYADAMAS_RT_PARTS)
    set(_obj "${CMAKE_BINARY_DIR}/rt_${part}.o")
    pa_runtime_object("${_pa_win_rt_cc}" "${CMAKE_SOURCE_DIR}/runtime/rt_${part}.c"
                      "${_obj}" -std=c11 -O2 -ffp-contract=off -mstackrealign
                      ${_pa_win_rt_extra_flags}
                      -I "${CMAKE_SOURCE_DIR}/runtime/win_shim")
    list(APPEND _pa_win_rt_objs "${_obj}")
  endforeach()
  foreach(_unit rt_win32_init rt_win_abi)
    set(_obj "${CMAKE_BINARY_DIR}/${_unit}.o")
    pa_runtime_object("${_pa_win_rt_cc}" "${CMAKE_SOURCE_DIR}/runtime/${_unit}.c"
                      "${_obj}" -std=c11 -O2 -ffp-contract=off -mstackrealign
                      ${_pa_win_rt_extra_flags}
                      -I "${CMAKE_SOURCE_DIR}/runtime/win_shim")
    list(APPEND _pa_win_rt_objs "${_obj}")
  endforeach()
  foreach(_unit win_shim posix_compat)
    set(_obj "${CMAKE_BINARY_DIR}/${_unit}.o")
    pa_runtime_object("${_pa_win_rt_cc}" "${CMAKE_SOURCE_DIR}/runtime/win_shim/${_unit}.c"
                      "${_obj}" -std=c11 -O2 -ffp-contract=off -mstackrealign
                      ${_pa_win_rt_extra_flags}
                      -I "${CMAKE_SOURCE_DIR}/runtime/win_shim")
    list(APPEND _pa_win_rt_objs "${_obj}")
  endforeach()
  set(PYADAMAS_WIN64_RT_ARCHIVE "${CMAKE_BINARY_DIR}/rt_win64_full.a")
  add_custom_command(
    OUTPUT "${PYADAMAS_WIN64_RT_ARCHIVE}"
    COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_SOURCE_DIR}/bootstrap/runtime_selfhost_win64_build.py"
            --build-dir "${CMAKE_BINARY_DIR}" --output "${PYADAMAS_WIN64_RT_ARCHIVE}"
    DEPENDS ${_pa_win_rt_objs}
            ${_pa_selfhost_bridges} ${_pa_selfhost_kernels}
            "${CMAKE_SOURCE_DIR}/runtime/selfhost/rt_abi.cpya"
            "${CMAKE_SOURCE_DIR}/bootstrap/runtime_selfhost.py"
            "${CMAKE_SOURCE_DIR}/bootstrap/runtime_selfhost_modules.py"
            "${CMAKE_SOURCE_DIR}/bootstrap/runtime_selfhost_win64_build.py"
            "${CMAKE_SOURCE_DIR}/bootstrap/win64_rt_exports.txt"
            "${CMAKE_SOURCE_DIR}/bootstrap/win64_rt_imports.txt"
            "${CMAKE_SOURCE_DIR}/bootstrap/seed.lock"
    COMMENT "Building self-hosted Win64 runtime rt_win64_full.a"
    VERBATIM)
  add_custom_target(pyadamas_rt_win64 ALL DEPENDS "${PYADAMAS_WIN64_RT_ARCHIVE}")
  install(FILES "${PYADAMAS_WIN64_RT_ARCHIVE}" DESTINATION bin)
endif()

# ── Bootstrap compiler build ─────────────────────────────────────────────────
set(_pa_seed_lock "${CMAKE_SOURCE_DIR}/bootstrap/seed.lock")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${_pa_seed_lock}")

if(PYADAMAS_SEED)
  set(_pa_seed_input "${PYADAMAS_SEED}")
else()
  if(WIN32)
    file(STRINGS "${_pa_seed_lock}" _pa_seed_path REGEX "^win64_seed_file=")
    string(REGEX REPLACE "^win64_seed_file=" "" _pa_seed_path "${_pa_seed_path}")
  else()
    file(STRINGS "${_pa_seed_lock}" _pa_seed_path REGEX "^seed_file=")
    string(REGEX REPLACE "^seed_file=" "" _pa_seed_path "${_pa_seed_path}")
  endif()
  set(_pa_seed_input "${CMAKE_SOURCE_DIR}/bootstrap/${_pa_seed_path}")
endif()

file(GLOB_RECURSE _pa_compiler_sources CONFIGURE_DEPENDS "${CMAKE_SOURCE_DIR}/src/*.py")
set(_pa_bootstrap_script "${CMAKE_SOURCE_DIR}/bootstrap/build.py")
set(_pa_bootstrap_deps
  ${_pa_compiler_sources}
  "${_pa_bootstrap_script}"
  "${_pa_seed_lock}"
  bootstrap/_pa_jobs.cpya
  bootstrap/pa_jobs_win.c
  bootstrap/units.py
  bootstrap/parallel.py
  bootstrap/objects.py
  bootstrap/module_graph.py
  bootstrap/interfaces.py
  tools/compiler_layout.py
  tools/selfhost_manifest.py
  tools/selfhost_splice.py)
if(EXISTS "${_pa_seed_input}")
  list(APPEND _pa_bootstrap_deps "${_pa_seed_input}")
endif()

set(_pa_bootstrap_cc "${CMAKE_C_COMPILER}")
if(_pa_target_win64 AND NOT WIN32)
  find_program(PYADAMAS_WIN64_CC NAMES x86_64-w64-mingw32-gcc REQUIRED)
  set(_pa_bootstrap_cc "${PYADAMAS_WIN64_CC}")
endif()

set(_pa_bootstrap_cmd
  "${Python3_EXECUTABLE}" "${_pa_bootstrap_script}"
  --build-dir "${CMAKE_BINARY_DIR}"
  --seed-revision "${PYADAMAS_SEED_REVISION}"
  --seed "${_pa_seed_input}"
  --target "${PYADAMAS_TARGET}"
  --cc "${_pa_bootstrap_cc}")
if(PYADAMAS_ALLOW_UNPINNED_SEED)
  list(APPEND _pa_bootstrap_cmd --allow-unpinned-seed)
endif()

if(PYADAMAS_SERIAL_BOOTSTRAP)
  set(_pa_bootstrap_phase serial)
else()
  set(_pa_objects_manifest "${CMAKE_BINARY_DIR}/bootstrap/objects.json")
  set(_pa_unit_outputs "")
  # Keep in sync with bootstrap/units.py::DEFAULT_SHARDS.
  foreach(i RANGE 0 21)
    string(CONCAT _padded "00" "${i}")
    string(LENGTH "${_padded}" _width)
    math(EXPR _first "${_width} - 3")
    string(SUBSTRING "${_padded}" ${_first} 3 _id)
    set(_unit "${CMAKE_BINARY_DIR}/bootstrap/objects/unit-${_id}")
    list(APPEND _pa_unit_outputs "${_unit}/code.o" "${_unit}/record.json" "${_unit}/unit-${_id}.py")
  endforeach()
  add_custom_command(
    OUTPUT "${_pa_objects_manifest}"
    BYPRODUCTS ${_pa_unit_outputs}
    COMMAND ${_pa_bootstrap_cmd} --phase objects --jobs "${PYADAMAS_BOOTSTRAP_JOBS}"
    DEPENDS ${_pa_bootstrap_deps}
    WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
    COMMENT "Compiling native bootstrap units"
    VERBATIM)
  set(_pa_bootstrap_deps "${_pa_objects_manifest}")
  set(_pa_bootstrap_phase link)
  # Start bootstrap compilation in parallel with runtime objects.
  add_custom_target(bootstrap_objects ALL DEPENDS "${_pa_objects_manifest}")
endif()

set(_pa_compiler_rt_dep "")
if(NOT _pa_target_win64)
  set(_pa_compiler_rt_dep "${PYADAMAS_RT_OBJ}")
else()
  set(_pa_compiler_rt_dep "${PYADAMAS_WIN64_RT_ARCHIVE}")
endif()

add_custom_command(
  OUTPUT "${PYADAMAS_BINARY}"
  BYPRODUCTS "${CMAKE_BINARY_DIR}/bootstrap/build.json"
  COMMAND ${_pa_bootstrap_cmd} --phase "${_pa_bootstrap_phase}"
  DEPENDS ${_pa_bootstrap_deps} ${_pa_compiler_rt_dep}
  WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
  COMMENT "Building native pyadamas (${_pa_bootstrap_phase})"
  VERBATIM)
add_custom_target(compiler ALL DEPENDS "${PYADAMAS_BINARY}")

install(PROGRAMS "${PYADAMAS_BINARY}" DESTINATION bin)
install(DIRECTORY stdlib DESTINATION lib/pyadamas PATTERN "__pycache__" EXCLUDE)

# ── Tests & utility targets ──────────────────────────────────────────────────
if(BUILD_TESTING)
  set(_pa_native_checks_deps compiler)

  if(NOT _pa_target_win64)
    foreach(_rt_test IN ITEMS nanbox_test list_self_suffix_test pending_free_test)
      add_executable(${_rt_test} "${CMAKE_SOURCE_DIR}/tests/runtime/${_rt_test}.c" "${PYADAMAS_RT_OBJ}")
      target_include_directories(${_rt_test} PRIVATE "${CMAKE_SOURCE_DIR}/runtime")
      target_link_libraries(${_rt_test} PRIVATE m pthread)
      list(APPEND _pa_native_checks_deps ${_rt_test})
    endforeach()

    add_test(NAME pyadamas_nanbox COMMAND nanbox_test)
    add_test(NAME pyadamas_list_self_suffix COMMAND list_self_suffix_test)
    add_test(NAME pyadamas_pending_free COMMAND pending_free_test)
    set_tests_properties(pyadamas_pending_free PROPERTIES TIMEOUT 30)
  endif()

  add_test(NAME pyadamas_compiler_smoke
    COMMAND "${PYADAMAS_BINARY}" run "${CMAKE_SOURCE_DIR}/tests/run/generator_throw_yield_from.py")
  set_tests_properties(pyadamas_compiler_smoke PROPERTIES
    WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}")

  add_test(NAME pyadamas_value_and_handoff
    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/test_p0_regressions.py" "${PYADAMAS_BINARY}")
  add_test(NAME pyadamas_register_liveness
    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/test_register_liveness.py" "${PYADAMAS_BINARY}")

  if(_pa_target_win64)
    set_tests_properties(pyadamas_value_and_handoff PROPERTIES TIMEOUT 900)
    set_tests_properties(pyadamas_register_liveness PROPERTIES TIMEOUT 180)
  else()
    set_tests_properties(pyadamas_value_and_handoff PROPERTIES TIMEOUT 180)
    set_tests_properties(pyadamas_register_liveness PROPERTIES TIMEOUT 180)
    # These assert SysV/AT&T assembly text labels, so they are Linux-only.
    add_test(NAME pyadamas_vector_paths
      COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/test_vector_paths.py" "${PYADAMAS_BINARY}")
    set_tests_properties(pyadamas_vector_paths PROPERTIES TIMEOUT 180)
    add_test(NAME pyadamas_application_paths
      COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tests/test_application_paths.py" "${PYADAMAS_BINARY}")
    set_tests_properties(pyadamas_application_paths PROPERTIES TIMEOUT 180)
  endif()

  add_custom_target(native_checks DEPENDS ${_pa_native_checks_deps})
endif()

add_custom_target(clean-modcache
  COMMAND ${CMAKE_COMMAND} -E remove_directory "${PYADAMAS_MODCACHE_DIR}"
  COMMENT "Removing pyadamas module cache")
