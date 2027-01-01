# Win64 完整运行时恢复可行性方案

> 只读分析，基于 HEAD `8aecaa18`（工作树 6 个未提交修改不在本文范围）。
> 范围：判断"恢复干净主机可重建的 Win64 完整运行时（`rt_win64_full.a`）"是否可行、要做什么、风险。
> 文中"实测"均在系统临时目录用本机 MinGW-w64 GCC 16.2.0（`x86_64-posix-seh`）完成并已清理，未写 `build/`。

## 结论摘要

**可行，但不是"重新打开一个 CMake target"，而是把退役后的自举运行时管线移植到 COFF/Win64。**
剩余 C 层基本可用，真正的工作量在 `bootstrap/runtime_selfhost.py` / `runtime_selfhost_modules.py` 的汇编后处理（纯 ELF/SysV 假设）和自举内核的 POSIX 外部依赖。

1. 现状下**干净 Windows 主机无法构建 `pyadamas.exe`**：`bootstrap/build.py:300-302` 要求 `rt_win64_full.a` 存在，而 CMake 已无该 target（`CMakeLists.txt:172-176`）。现有 `build/win` 能跑，只是因为残留了 12-26 的旧归档（早于 12-30 的退役提交 `d3853168`）。
2. 现有 pinned Win64 seed（`bootstrap/seed.lock:7` 的 `dd3016…`）**可以**用 `asm --target=win64` 把自举内核编译成 COFF 目标（实测 `runtime/selfhost/byte_hash.py`，mingw `as` 可汇编）；`build/win/pyadamas.exe` 同理。它不构成障碍；障碍是现有 Python 管线只接受 ELF 汇编文本和 SysV 符号表布局。
3. 退役后剩下的 16 个 C 源（13 个 `PYADAMAS_RT_PARTS` + `rt_win32_init.c` + `rt_win_abi.c` + `win_shim.c`）用本机 mingw `-Werror` 全部零警告编译通过；18 个仍在用的 C 桥也全部能交叉编译为 Win64 目标。C 层不是主要障碍。
4. 自举内核（`runtime/selfhost/*.py`，`RUNTIME_MODULES` 共 51 个模块）里**没有任何 `_WIN32`/平台分支**，统一直接调用 POSIX 符号（`clock_gettime`、`localtime_r/gmtime_r`、`iconv_*`、`statvfs`、`sysconf`、`realpath`、`setenv/unsetenv`、`memmem`、`__errno_location` 等）；原来 C 单元里的 Win32 适配（退役前 `rt_os.c` 24 行、`rt_path.c` 22 行、`rt_os_path.c`/`rt_os_system.c` 各 9 行 `#ifdef _WIN32`）已随退役消失。Win64 需要把这些补进 `runtime/win_shim`。
5. 最大障碍：把 `leaf_assembly()`/`module_assembly()`/`pointer_metadata()` 的 ELF 文本改写与 `nm -P` 解析改成 COFF 版本，并补齐全套 POSIX shim 后重建 Win64 符号闭合。工作量约 3–5 人周（单模块顺序），风险中高但可控。

---

## 1. 现状与产物构成

### 1.1 Linux `rt.o` 如何组成

入口 `CMakeLists.txt:112-131`：先在 `${CMAKE_BINARY_DIR}` 用 `-std=gnu11 -O2 -ftls-model=local-exec` 编译 `PYADAMAS_RT_PARTS`（`CMakeLists.txt:84`，共 13 个 C 单元：`core_gc_stats rc gc eh subprocess subprocess_posix subprocess_win personality cffi vthread vthread_switch net net_win`），再由 `bootstrap/runtime_selfhost_build.py:18-28` 调用 `runtime_selfhost.build(work, use_reference=False)` 拼装成单个可重定位对象 `rt.o`。

`bootstrap/runtime_selfhost.py::build()`（`:890-1010`）的四类输入：

| 组成 | 来源 | 说明 |
|---|---|---|
| 残余 C 单元 | `build/native/rt_<part>.o`（`retired_base` `:852-887`） | 与桥/叶冲突的公共符号用 `objcopy --redefine-sym s=original_s` 降级为私有回退 |
| C 桥 | 18 个文件：`REDUCE_BRIDGE` + 16 个 `P2_BRIDGES`（`:119-500`）+ `runtime_selfhost_functools_finish.c`（`:911`） | `cc -std=gnu11 -Iruntime -O2 -fno-optimize-sibling-calls`（`:915-916`）后 `ld -r -o bridge.o`（`:918`） |
| 叶内核（leaf） | 19 个 `.py` 源：`int_bits.py`/`scalar_math.py`/`reductions.py` + 16 个 P2 包（`:23,36,86,546-548`） | `COMPILER asm -O2` → `cc -c` → `nm -P` 找 `pyadamas_fn_*` → 抽出单函数汇编重汇编 → `objcopy --add-symbol pilot_<name>=.text:0x<off>,local,function`、`--redefine-sym`、`--globalize-symbol`（`:813-833`） |
| 自举模块 | `runtime/selfhost/*_mod.py`，`RUNTIME_MODULES` 51 个（`runtime_selfhost_modules.py:15-703`） | `COMPILER asm -O2` → `module_assembly()` 文本裁剪（`:845-949`）→ `objcopy` 重命名/全局化/弱化（`:972-980`）→ `nm -u` 对照白名单（`:705-823,982-985`） |

最终 `ld -r -o rt.o base bridge leaves modules`（`:982`），`objcopy --localize-symbol` 隐藏内部符号（`:998`），并做绑定一致性（`:1013-1017`）、与 `REFERENCE=build/native/rt_reference.o` 的导出/导入相等校验（`:999-1003`）。桥的导入符号用一份硬编码的 Linux/glibc 名单严格校验（`:919-974`，含 `pthread_mutex_*`、`_Unwind_Backtrace`、`dladdr`、`__isoc23_strtoll`、`getrlimit`、`statvfs`、`iconv`、`__errno_location`、`_longjmp`、`_GLOBAL_OFFSET_TABLE_` 等）。

### 1.2 Win64 缺什么

- `CMakeLists.txt:147-170` 只构建 `runtime/win_min/rt_win_min.c`（`rt_win_min.o`，411 行，导出 56 个全局符号），`:172-176` 打印"full runtime 不可用"警告；退役提交删除了 `pyadamas_rt_win64` target、`install(FILES rt_win64_full.a)`、`rt_win64_seed.a` 以及 Win64 的 `_pa_compiler_rt_dep`（现 `:260-263` 仅非 win64 依赖运行时）。
- 旧归档构成可从残留物确认：`build/win/win64_rt/` 49 个 COFF 对象（47 个退役/残余 `runtime/rt_*.c` + `rt_win32_init.o` + `rt_win_abi.o` + `win_shim.o`），`build/win/rt_win64_full.a` 1,729 个全局定义符号；`tools/build_win64_rt.sh:99-108` 仍按 `runtime/*.c + runtime/win_shim/win_shim.c` 全量 glob 归档（今天只剩 16 个源，归档将缺 1,600+ 符号）。
- 旧 `build/win/rt_win64_full.a` 时间 12-26 22:06，早于退役提交（12-30 21:48）。`build/win/bootstrap/build.json` 的 `binary_sha256` 与当前 `pyadamas.exe` 一致，但运行时 sha 仍指向该旧归档，**不能作为干净主机证明**。
- 仍强依赖 `rt_win64_full.a` 的调用点：
  - `bootstrap/build.py:300-302`（link 阶段硬性检查）、`:201`（`PYADAMAS_WIN64_RT`）
  - `bootstrap/parallel.py:148-154`（`win64_runtime()`）、`:170-173`（`cc … -u pa_win32_init rt_lib -lws2_32 -ladvapi32 -Wl,--stack,16777216`）
  - `bootstrap/gate.py:797`（读 sha）、`:930`（`build_targets("win64")` 仍请求 `pyadamas_rt_win64`）、`:142-175`（7 条 lane）
  - `bootstrap/verify_win64.py:49`（三代固定点）
  - `.github/workflows/selfhost.yml:253,258`（`cross-win64`）、`:189-201`（`windows` job）；`release.yml:190`（`gate.py --win64`）
  - `tools/win_smoke.py:85`、`tools/win_corpus.py:375,405`；另有 `tools/compile_suite.py:206`、`tools/table_suite.py:580`、`tools/multilang_bench.py:269`、`tools/check_win64_target.sh:7-9`
  - 编译器侧：`src/backend/abi.py:115-119` 定义 `TARGET_WIN64` 运行时名 `rt_win64_full.a`、回退名 `rt_win_min.o`、链接库 `-lws2_32 -ladvapi32`。

### 1.3 残余 C 单元对 Win64 的适用性

实测（临时目录，`-std=c11 -O2 -ffp-contract=off -mstackrealign -Iruntime -Iruntime/win_shim`，零警告）16 个源全部可编译：

| 源 | 角色 / Win64 注意点 |
|---|---|
| `runtime/rt_core_gc_stats.c`、`rt_rc.c`、`rt_gc.c` | RC/GC 统计与回收，含 `#ifdef _WIN32`（`rt_gc.c` 3 处），旧 Win64 全量归档已验证 |
| `runtime/rt_eh.c` | 异常栈；`PA_MT_TLS void* pa_eh_current`（`rt_eh.c:43`）依赖 TLS |
| `runtime/rt_personality.c` | 展开 personality（616 行），与 SEH 并存，旧归档包含 |
| `runtime/rt_cffi.c` | cimport 动态装载；旧归档包含 |
| `runtime/rt_vthread.c`、`rt_vthread_switch.c` | 绿色线程/上下文切换；`_Thread_local PaVtM* vt_tls_m`（`rt_vthread.c:278`）、多处 `PA_MT_TLS`（`:83,956,968,991,1379`） |
| `runtime/rt_net.c`、`rt_net_win.c` | 网络；`rt_net_win.c` 通过 `win_shim/ws2_lazy.h` 延迟加载 ws2_32 |
| `runtime/rt_subprocess.c`、`rt_subprocess_posix.c`、`rt_subprocess_win.c` | 子进程；Win 版实现在 `rt_subprocess_win.c` |
| `runtime/rt_win32_init.c` | `_setmode(stdout/stderr,_O_BINARY)` + `setvbuf(stderr,_IONBF)`（`:9-16`），由链接参数 `-u pa_win32_init` 强制拉入 |
| `runtime/rt_win_abi.c` | 旧 16 字节 `PaAnyPair` 返回桥（`:1-5` 注明仅为遗留对象兼容；新后端用隐藏出参，不依赖但旧归档含它） |
| `runtime/win_shim/win_shim.c`（327 行） | 提供 `opendir/readdir/closedir`、`lstat`、`uname`、`getuid/geteuid/getppid`、`_environ`、`pa_win_urandom`（advapi32 懒加载）、ws2 懒加载、`strptime`（`:23-327`） |

**残余 C 单元对 Win64 的适用性结论**：全部可编译；它们原本就在旧 Win64 全量归档中。TLS 在本机 mingw 16.2.0 上是原生 PE TLS（`_tls_index` + `.tls$`，实测无 emutls），`tools/build_win64_rt.sh:32-38` 的 clang 回退与旧 CMake 的 `-DPA_MT_TLS=` 仅服务于 `PRE_TLS_SEEDS`（`parallel.py:142-145` 两个旧摘要）；当前 pinned 种子 `dd3016…` 不在其中，`win64_runtime()` 走 `rt_win64_full.a`，不必再产 `rt_win64_seed.a`。

**缺口在退役的 65 个 C 单元**：它们包含的 Win32 适配分支（退役父提交中 `rt_os.c` 24 行、`rt_path.c` 22 行、`rt_os_path.c`/`rt_os_system.c` 各 9 行、`rt_time.c`/`rt_task.c` 各 1 行 `_WIN32`）没有迁入自举内核；`runtime/selfhost/*.py` 中匹配 `_WIN32|win32|Windows|os.name` 的文件数为 0。内核通过 `rt.<name>` 直接绑定的外部符号对 mingw 头文件探测（`-Werror` 语义下未声明）显示 Win64 缺：`clock_gettime`、`localtime_r`、`gmtime_r`（mingw 无 POSIX 别名）、`iconv/iconv_open/iconv_close`、`realpath`、`setenv/unsetenv`、`statvfs`、`sysconf`、`getpid`、`memmem`、`__errno_location`、`poll`（需 winpthreads 头）以及 `dladdr`/`_Unwind_*`（`debug_finish`/`diag_finish` 桥与模块使用）。`pthread_mutex_*` 由 mingw `posix-seh` 默认链接的 winpthreads 提供（旧归档同样只显式链接 `-lws2_32 -ladvapi32`）。`win_shim` 目前只覆盖其中 8 个家族，其余必须补 C shim（或在模块里做平台分支，但自举内核无此机制）。

**C 桥**：`runtime_selfhost.py` 实际编译的 18 个桥（含 `core_finish` 的 `<sys/mman.h>`/`<sanitizer/asan_interface.h>`、`exc_finish` 的 `<sys/resource.h>`、`debug/diag_finish` 的 `<unwind.h>`/`<dlfcn.h>`、`reductions` 的 `<immintrin.h>`）用 mingw `-std=gnu11 -Iruntime -O2` 实测全部编译成功；但 `build()` 里 `required`/`allowed` 导入集合（`:919-974`）是 glibc/SysV 专属，Win64 下必然不匹配，需要按目标拆分。

### 1.4 自举内核/桥在 Win64 侧如何编译与链接（现状机制）

`runtime_selfhost.py` 的调用方式（关键行）：

- 编译器：`COMPILER = NATIVE/"pyadamas"`（`:25`）；`runtime_selfhost_build.py:22-23` 把它覆盖为 `args.build_dir` 与 `seed`。`run()`（`:565-573`）清掉 `PYADAMAS_*/BOOTSTRAP_*` 环境，设 `LC_ALL=C`、`PYADAMAS_RT_O`、`PYADAMAS_NO_PROGCACHE=1`，`subprocess.run(args, cwd=ROOT, timeout=60)`。
- 编译内核：`run(COMPILER, "asm", "-O2", source.relative_to(ROOT), "-o", asm)`（`:815`、`:960`），**未传 `--target=`**——Linux 上默认 SysV；Win64 版必须加 `--target=win64`（或 `PYADAMAS_TARGET=x86_64-win64`，`src/backend/win64.py` 据此切换寄存器、`@secrel32`、`.seh_*`、`.rdata,"dr"` 等，见 `win64.py:44-67,187-218`）。
- 提取符号：`nm -P [--defined-only|-u|-g]`（`:745-746`），函数定位用正则 `pyadamas_fn_[0-9]+<name>_[0-9]+` 且类型 `t/T`（`:756-761`）；`one_symbol` 取第 3 列（`:749-753`）。
- 汇编与链接：`cc -c -x assembler -`（`:824,970`）、`ld -r`（`:918,982`）、`objcopy --redefine-sym/--globalize-symbol/--add-symbol/--weaken-symbol/--localize-symbol`（`:831-832,972-980,998`）。

**Win64 不兼容点（已实测）**：

| 机制 | ELF/Linux 现状 | Win64/COFF 实际 |
|---|---|---|
| 汇编文本边界 | `.type sym,@function` / `.size sym,.-sym`（`leaf_assembly` `:787-802` 强依赖） | `asm --target=win64` 不发射 `.type`/`.size`，只发 `.seh_proc sym`/`.seh_endproc`（`win64.py:187-197` 明确 `gnu_cfi` 才发 ELF 指令） |
| 节名 | `.section .data.rel.ro,"aw",@progbits`（`pointer_metadata` `:767-784`） | `.section .rdata,"dr"`；字面量池/扫描掩码用 `.section .rdata,"dr"` + `.text` 切回，无 `.popsection` |
| 汇编器接受度 | GNU `as` 接受 `.type/@object/.size/.note.GNU-stack` | mingw `as` 2.47 实测报错：`.type foo, @function`（Error）、`.size foo, .-foo`（junk）、`.note.GNU-stack,"",@progbits`（junk）；`module_assembly` 还追加 `.type gname,@object`/`.size`（`:871-877,940`） |
| 模块裁剪 | `module_assembly` 跳过 `pyadamas_fn_0__pa_main` 依赖 `.size pyadamas_fn_0__pa_main,`（`:903-919`） | Win64 无 `.size`，该循环永不结束，会丢弃整个模块；`FORBIDDEN_REFS`（`:825-832`）与 Win64 的 `.Ldbgtab`/`pyadamas$_1_1entry_*` 布局也需重新核对 |
| 符号表 | `nm -P` 4 列 `name type value size` | mingw `nm -P` 3 列 `name type value`（实测 `pyadamas_fn_1f_1 t 420`，值为节内偏移；无 size 列，`--add-symbol` 的 `0x<offset>` 仍可用） |
| objcopy | `--redefine-sym/--globalize-symbol/--add-symbol` | mingw objcopy 2.47 实测三者对 COFF 均生效；`ld -r` 对 COFF 可用性需专门验证 `.pdata/.xdata` 合并 |
| 桥/依赖校验 | `required`/`allowed`（`:920-974`） | 必须按 Win64 重写（winpthreads、msvcrt、`_tls_index`、`__chkstk`、`_errno`、`_setjmp`、DLL 导入表等） |
| `--ftls-model=local-exec` / `.note.GNU-stack` | Linux 专用 | 不影响 Win64；Win64 用 SEH |

**TLS / personality / 异常 / objcopy leaf 替换的跨平台性总结**：TLS 已跨平台（工具链原生 PE TLS，无需 clang/`PA_MT_TLS=`，除非继续支持两个旧 seed 摘要）；异常/`rt_eh.c`/`rt_personality.c` 与桥的编译可跨平台，但 Win64 代码走 `.seh_proc`，C 侧仍用 `rt_eh` 的 `pa_eh_*`/longjmp 机制，需要 gate 实测；**objcopy 重命名/全局化/加符号本身跨平台可用，但围绕它的汇编文本生成与裁剪（leaf/module/pointer metadata）完全是 ELF 专用，必须新增 COFF 分支。**

---

## 2. 方案 A：恢复产线（推荐，但需按阶段落地）

### 2.1 从 Windows 主机（及可选 Linux 交叉）构建 `rt_win64_full.a` 的步骤

1. **CMake：恢复 Win64 运行时 target**（`CMakeLists.txt`，保持 `PYADAMAS_RT_PARTS` 单行，注释 `:83` 要求 `tests/check_size.sh` 解析）
   - 为 `PYADAMAS_RT_PARTS` 的 13 个 `runtime/rt_<part>.c` 增加 Win64 对象规则，输出到 `${CMAKE_BINARY_DIR}/rt_<part>.o`（与 `runtime_selfhost.py` 的 `NATIVE/rt_<part>.o` 命名对齐），flags：`-std=c11 -O2 -ffp-contract=off -mstackrealign -I runtime -I runtime/win_shim ${PYADAMAS_RUNTIME_WARNINGS}`（实测零警告）。
   - 追加 `rt_win32_init.c`、`rt_win_abi.c`、`win_shim/win_shim.c` 三个对象（旧 target 的等价集合，见退役前 `CMakeLists.txt` 的 `_pa_win_rt_objs`）。
   - 新增自定义命令：`OUTPUT ${CMAKE_BINARY_DIR}/rt_win64_full.a`，`COMMAND python -B bootstrap/runtime_selfhost_win64_build.py --build-dir ${CMAKE_BINARY_DIR} --output ${CMAKE_BINARY_DIR}/rt_win64_full.a`，DEPENDS 上述对象 + 18 个 `bootstrap/runtime_selfhost*.c` + `runtime/selfhost/*.py` + `runtime/selfhost/rt_abi.cpya` + `runtime_selfhost*.py` + `bootstrap/seed.lock`（仿 Linux `:114-128`）。
   - 恢复 `add_custom_target(pyadamas_rt_win64 ALL DEPENDS …)`（`_pa_target_win64` 时）与 `install(FILES rt_win64_full.a DESTINATION bin)`；删除 `:172-176` 警告；在 `:260-263` 恢复 Win64 的 `_pa_compiler_rt_dep`，让 `compiler` 在运行时归档之后链接。
   - 保留 `pyadamas_rt_win_min` 不变；`rt_win64_seed.a` 可暂不恢复（仅当要支持 `PRE_TLS_SEEDS` 两个旧摘要时，按退役前逻辑加 `-DPA_MT_TLS=` 归档）。
   - 可选：恢复退役前的 Windows CTest `nanbox_test`/`list_self_suffix_test`/`pending_free_test` 链接规则（当前 `CMakeLists.txt:279-322` 在 `WIN32` 下只剩 3 个 Python 测试）。
2. **新增 Win64 运行时构建脚本** `bootstrap/runtime_selfhost_win64_build.py`：复用 `bootstrap/build.py` 的 `seed_info/ensure_source_seed/ensure_seed(host_seed)` 取 pinned seed，设 `pilot.NATIVE=build_dir`、`pilot.COMPILER=seed`、`pilot.TARGET="x86_64-win64"`，调用新的 `build(work, target="win64", use_reference=False)`，把候选归档（`ar rcs`，参考 `tools/build_win64_rt.sh:107-108`）写到 `--output`。
3. **移植 `runtime_selfhost.py` / `runtime_selfhost_modules.py`**（见 2.2）。
4. **扩展 `runtime/win_shim`**：补齐自举内核用到的 POSIX 表面（见 1.3 列表）：`localtime_r`/`gmtime_r`、`clock_gettime`（`QueryPerformanceCounter`/`GetSystemTimePreciseAsFileTime`）、`iconv_open/iconv/iconv_close`（走 `MultiByteToWideChar`/`WideCharToMultiByte` 或现成 utf8 辅助 `win_shim/utf8_codec.h`）、`memmem`、`realpath`（`_fullpath`）、`setenv/unsetenv`（`_putenv_s`）、`statvfs`（`GetDiskFreeSpaceExW`）、`sysconf`（`_SC_PAGE_SIZE` 等）、`getpid`（`_getpid`）、`__errno_location`（`_errno` 包装）、`poll`（winpthreads 已有，或转 `WSAPoll`/`WaitForMultipleObjects`）、`dladdr` 与 `_Unwind_Backtrace/_Unwind_GetIP/_Unwind_GetCFA` 的 Win64 替身（或用 SEH/`RtlCaptureStackBackTrace` + `dbghelp` 的等价实现，并相应调整 `debug_finish`/`diag_finish` 的桥或模块）。全部放进 `win_shim/win_shim.c` 或新 `.c` 并加入归档；`win_shim/win_shim.c` 已用 `ws2_lazy.h`/`utf8.h` 的先例。
5. **可选 Linux 交叉**：Linux 主机装 `gcc-mingw-w64-x86-64 binutils-mingw-w64-x86-64`（`selfhost.yml:229-239` 已有），把 `runtime_selfhost_win64_build.py` 的工具链抽象指向 `x86_64-w64-mingw32-{gcc,as,ld,ar,objcopy,nm}`；种子须能产出 Win64 汇编——可用 Win64 pinned 种子（Wine，`verify_win64.py:21-26` 的 `wine` driver 先例）或确认 Linux 种子支持 `--target=win64`。交叉产线只解决"可构建"，验收仍需 Windows 主机/Wine 跑 `tools/check_win64_target.sh`（`selfhost.yml:255-259`）。
6. **清理/更新 `tools/build_win64_rt.sh`**：该脚本当前按 `runtime/*.c + win_shim/*.c` 全量归档（`:99-108`），恢复后要么改为委托 CMake 新 target，要么显式输出版本化对象列表并在注释中声明由 CMake 生成归档；不要让它产出缺符号的"伪 full"归档。

### 2.2 `runtime_selfhost.build` 的可移植性改造点（逐条）

1. **工具链抽象**：`cc`/`nm`/`objcopy`/`ld`/`ar` 不再硬编码（`:746,816,824,831-832,884,915,918,982,998` 等），由 `target` 提供；`run()`（`:565-573`）在 win64 下设置 `PYADAMAS_TARGET=x86_64-win64`，并保留 `PYADAMAS_MODCACHE` 指向工作目录避免污染。
2. **编译器目标**：`compile_leaves`（`:815`）与 `compile_module`（`runtime_selfhost_modules.py:960`）的 `asm` 调用对 win64 追加 `--target=win64`；验证输出为 GAS-COFF（实测 `asm --target=win64` 输出可被 mingw `as` 汇编）。注意同一 kernel 在 Win64 下生成的函数名仍为 `pyadamas_fn_N<name>_M`，但无 `.type`/`.size`，且入口是 `pyadamas_fn_0__pa_main` + `main`。
3. **符号解析（COFF）**：把 `symbols()`/`one_symbol()`/`select_function()`（`:745-761`）改成按目标解析 `nm -P` 输出；COFF 第 3 列是节内偏移而非 ELF 的 value/size 组合，不能当 size 用；过滤 `T/t/D/B/R/V/W` 的单字母类型不变（实测一致）。`retired_base`（`:852-887`）读取的 `rt_<part>.o` 须为 COFF 对象，`--redefine-sym` 在 COFF 上可用（实测）。
4. **leaf 抽取（COFF 版 `leaf_assembly`）**：
   - 用 `.seh_proc <sym>` / `.seh_endproc` 或"`nm` 偏移 + 下一个符号偏移"确定函数边界（Win64 汇编每个函数都有 `.seh_proc`/`.seh_endproc`，见 `win64.py:187-197` 与实测 `k.s`）。
   - 输出 COFF 合法语法：`.text` + `.p2align 5` + 函数体 + `.globl <target>`；**不要**输出 `.type`/`.size`/`.note.GNU-stack`；字面量与 `.Lscanmask` 放 `.section .rdata,"dr"`。
   - `pointer_metadata`（`:764-784`）改为识别 `.section .rdata,"dr"` 起始的字面量池、以及以 `.text`（而非 `.popsection`）结束的扫描掩码块。
   - 重写 `check_dependencies`（`:805-810`）/`CALL_GUARDS`：Win64 叶允许的未定义符号加入 `_tls_index`（TLS 访问）、`__chkstk`/`_fltused`（若代码生成出现）、去掉 `_GLOBAL_OFFSET_TABLE_`；按 `nm -P -u` 单符号名比较。
   - `objcopy --add-symbol pilot_<name>=.text:0x<offset>,local,function` 与 `--redefine-sym`/`--globalize-symbol` 在 COFF 上实测生效；offset 取 `nm` 第 3 列偏移（节内偏移需按 `.text` 起始校正为 0 基）。
5. **模块裁剪（COFF 版 `module_assembly`，`runtime_selfhost_modules.py:845-949`）**：
   - 丢弃 `pyadamas_fn_0__pa_main` 的判据改为 `.seh_proc pyadamas_fn_0__pa_main` … `.seh_endproc`（或直接用 `objcopy --localize-symbol`/`--redefine-sym` 处理 `main` 与入口，避免文本裁剪的脆弱性）。
   - 保留 `.Lstrtab` 之前的 `.rdata,"dr"` 字面量（当前只剥离 `.data.rel.ro`，COFF 下需同步适配，否则 `.section .rdata,"dr"` 会与后注入的 `.bss` 冲突）。
   - 剥离 `.Ldbg*`/`.loc`/`.Lshim*`/`.Ldbgtab` 时按 Win64 实际布局核对（实测 win64 输出含 `.Ldbgtab`、`.Lshim*`、`.seh_proc .Lshim*`、`.Lf0/.Lf0e`、`.LdbgStart*`）。
   - `.bss` 全局量注入（`:870-877`）去掉 `.type @object`/`.size`，只保留 `.bss` `.align 8` `label:` `.zero N`；`ptr_aliases` 的 `.data`/`.quad` 在 COFF 下需验证 PE 重定位（允许则保留，否则改为 C 侧导出指针变量）；`exported_bss`/`weak_bss`（`:975-978`）的 `--weaken-symbol` 需在 COFF 上实测（mingw objcopy 支持性待验证），否则用 `.weak` 或放弃弱符号并调整 `del_mod`/`lang_finish_mod`。
   - `FORBIDDEN_REFS`（`:825-832`）加入 Win64 的 `pyadamas$_1_1entry_1_1$...` 形态（只应出现在被丢弃的 `main`/`.Lstrtab` 之后区域，不应残留在模块函数中）。
6. **桥的编译与导入校验**：桥用 mingw `cc -std=gnu11 -Iruntime -O2 -fno-optimize-sibling-calls -mstackrealign`（实测 18 个全过）；`ld -r` 用 mingw `ld`（须验证 `.pdata/.xdata` 合并、重定位保留）；`:919-974` 的 `required`/`allowed` 拆成 `SYSV`/`WIN64` 两套，Win64 白名单由实际链接结果收敛（`pa_*` 自定义符号 + msvcrt/ucrt + winpthreads + ws2_32/advapi32 导入 + `_tls_index` + `_setjmp/__intrinsic_setjmp` 等），不再照搬 `pthread`/`_Unwind_*`/`dladdr`/`__isoc23_strtoll`/`getrlimit`/`statvfs`/`iconv`/`__errno_location`/`_GLOBAL_OFFSET_TABLE_`。
7. **`retired_base` 与导出校验**：`use_reference=True` 时以 `build/native/rt_reference.o` 为基准（`:891`）仅适用于 SysV；Win64 用 `use_reference=False`（`runtime_selfhost_build.py:26`），改为对照旧 `build/win/rt_win64_full.a` 的全局符号/未定义符号快照（首次生成后固化进仓库，作为 Win64 的 `REFERENCE` 等价物），至少校验：`pa_*` 导出集合不减少、无未定义 `pa_*`、无残留 `original_*`/`pilot_*`/`kernel_*` 公共泄漏。
8. **验证函数**：`verify()`（`:1190-1345`）与 `main()`（`:1348-1350`，显式 `sys.platform != "linux"` 拒绝）是 Linux 专用，不在 Win64 产线复用；Win64 的等价验证交给 `gate.py --win64`（2.5）。

### 2.3 关键问题明确回答

**Q1：现有 Windows seed（`seed.lock` 的 `win64_seed_file` / `build/win/pyadamas.exe`）能否把 selfhost 内核编译为 Win64 对象？**
能（编译出 `.s` 与 COFF `.o` 这一层）。本机实测：
- `bootstrap/seed.lock:7` 的 `win64_seed_sha256=dd301655…` 对应 `build/win/bootstrap/seed-cache/8457f4…/seed.exe`（`--version` 输出 `pyadamas 0.954.1.20261228`）；
- 用该 seed 执行 `asm --target=win64 -O2 runtime/selfhost/byte_hash.py -o bh.s` 成功，产物含 `.seh_proc`/`.section`/`.Lstrtab`，mingw `as` 汇编通过，`nm -P` 可见本地函数 `pyadamas_fn_1rt_fnv_1 t 240` 与模块全局 `pyadamas$_1_1entry_1_1$v$0$g$rt_fnv B`。
- `build/win/pyadamas.exe`（sha 前缀 `6589b74b…`，与 `build/win/bootstrap/build.json` 一致）同样支持 `asm --target=win64`。
- 但 seed 只解决"生成 COFF 汇编/目标"；**现有 `runtime_selfhost.py` 不能直接消费它**，因为 1.4 表中的 ELF 文本后处理、`nm` 布局、导入白名单、POSIX 符号闭合都需先改造。另注意 `runtime_selfhost.py::main()`（`:1349-1350`）硬性拒绝非 Linux 平台，必须由新脚本调用 `build()` 而不是直接跑 `main()`。

**Q2：`runtime_selfhost.py` 如何调用 COMPILER、如何提取符号与链接？**
- 调用：`run(COMPILER, "asm", "-O2", <源相对 ROOT 路径>, "-o", <asm>)`（`:565-573,815,960`），`COMPILER` 由 `runtime_selfhost_build.py:22-23` 设为 pinned seed；不传 `--target`。
- 提符号：`nm -P [--defined-only|-u|-g] <obj/.a>`（`:745-761,856-865,919,1000-1007`）；叶函数名匹配 `pyadamas_fn_[0-9]+<name>_[0-9]+` 且类型 `t/T`；桥/模块导出检查用类型集合 `T/D/B/R/V/W` 与 `t/T`。
- 链接：`ld -r -o bridge.o <adapters>`（`:918`）与 `ld -r -o rt.o <base> bridge <leaves> <modules>`（`:982`），之前/之后用 `objcopy` 重命名、全局化、弱化、本地化（`:831-832,884,972-980,998`）。

**Q3：`bootstrap/build.py` 与 seed 约束**
- `build.py:300-302` 只在 `args.phase != "objects"` 时要求 `rt_win64_full.a`；`phase=objects` 仍可先编译 22 个单元（`parallel.py:74-83` 用 seed 生成 canonical 汇编，mingw/as 路径 `parallel.py:114-118` 在 Windows 宿主直接 `as`），最后 `link` 失败。恢复产线必须让 CMake 先产归档；`build.py:201` 把 `PYADAMAS_WIN64_RT` 固定为 `build/rt_win64_full.a`，因此归档必须落在 build 根目录（不能只放 `win64_rt/`）。
- `parallel.win64_runtime()`（`parallel.py:148-154`）：种子 `dd3016…` 不在 `PRE_TLS_SEEDS`，直接用 `rt_win64_full.a`；`link`（`:164-179`）用 `cc`（CMake 传 `--cc`，Windows 下默认 `gcc`，`build.py:289`）链接 22 个 `code.o` + `pa_jobs_win.o` + `-u pa_win32_init` + 归档 + `-lws2_32 -ladvapi32 -Wl,--stack,16777216,--no-insert-timestamp`；归档必须自带 `pa_win32_init` 定义（`rt_win32_init.c` 编入）且不重复定义 `pa_jobs_win.c` 中的符号。
- 种子约束：`seed.lock:6-9` 固定 `win64_seed_commit=ef8864b…`、sha `dd3016…`、url；干净主机离线需预置 `PYADAMAS_SEED_CACHE`（`build.py:41-49,73-77`），否则首次联网下载；`bootstrap/seeds/` 目录在仓库中不存在（仅缓存于 `%LOCALAPPDATA%/PyAdamas/seeds`）。运行时不重编 `src/`，内核由 seed 编译，因此 seed 与编译器源码版本绑定，但运行时归档的"编译器"是 seed 不是新 `pyadamas.exe`——这是与 Linux `runtime_selfhost_build.py` 一致的既有设计。

### 2.4 验收步骤（干净主机）

1. 清理 `build/win`，按 `selfhost.yml:189-197` 配置：`cmake -S . -B build/win -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=<msys2 ucrt64 gcc>`；`cmake --build build/win --target pyadamas_rt_win64 compiler -j N`（默认 target 应同时包含两者）；确认 `build/win/rt_win64_full.a`、`build/win/rt_win_min.o` 均生成，且 `.\build\win\pyadamas.exe --version` 可运行。
2. 归档自检：`nm -g --defined-only build/win/rt_win64_full.a` 的 `pa_*` 集合不少于旧快照的 1,729 个全局定义符号；`nm -u` 无未解析 `pa_*`/`original_*`/`kernel_*` 公共符号；`ar t` 含 16 个 C 对象 + 51 个模块对象 + 叶对象 + 桥对象。
3. `python bootstrap/verify_win64.py build/win --jobs <fp_jobs>`：22 单元两代新编译、`stage2 == stage3` 的对象/PE 字节相等，写 `build/win/bootstrap/win64-fixedpoint.json` 且 `passed=true`、`stage1 == pyadamas.exe` sha。
4. `python bootstrap/gate.py --win64 --no-build --jobs N`（或 `bash tools/checkall.sh --win64`）：7 条 lane（`layout`、`test_win_corpus`、`ctest`、`win_smoke`、`fixedpoint`、`O0`、`O2`）全部 rc=0；`gate-win64.json` 中 `binary_sha256`/`rt_sha256` 与运行前后文件一致且跨 `win-corpus-0/2.json` 一致；`win_smoke` 60 项、`O0/O2` 全量 1,022 文件按白名单 skip 后全部 ok；`build/win/bootstrap/build.json::binary_sha256 == sha(pyadamas.exe)`（`gate.py:800-804`）。
5. 发布路径：`python tools/make_release_win.py build/win` 解包自检通过（其 zlib/urllib/calendar 示例依赖完整运行时，现状无法在干净主机运行）。
6. CI：`selfhost.yml` 的 `windows` job（`:128-214`）与 `cross-win64` job（`:216-259`）全绿；`release.yml:190` 同步恢复。

### 2.5 主要风险（按严重度）

1. **COFF 汇编后处理正确性**：`.seh_proc/.seh_endproc` 边界、`.pdata/.xdata` 在 `ld -r` 合并、`.quad` 绝对重定位进 PE、`.Lscanmask` 位置——错误会导致运行时崩溃或静默错算；需要单元级（每个 kernel 生成的叶/模块单独汇编+符号审计）和 gate 双层验证。
2. **POSIX 符号缺口**：`iconv_*`、`clock_gettime`、`localtime_r/gmtime_r`、`statvfs`、`sysconf`、`dladdr`、`_Unwind_*` 等 shim 的语义偏差（时区、编码、回溯）会触发 `datetime/time/path/os/file/debug` 大量语料失败；这是第二阶段最大不确定项。
3. **符号闭合与弱符号**：`pa_has_del_classes` 等 `weak_bss`（`runtime_selfhost_modules.py:555-563`）在 COFF 的弱符号/`--weaken-symbol` 支持待验证；若不可用需改模块接口。
4. **链入旧符号/重复定义**：`rt_win_abi.c`、`rt_win32_init.c`、`win_shim.c` 与模块/叶之间符号冲突（如 `pa_win32_init`、`pa_any_*_t_win` 仅遗留）；`original_*` 回退重命名在 COFF 上需逐单元核对。
5. **工具链漂移**：CI 用 MSYS2 UCRT64 GCC（可能非 posix 线程模型）；若出现 emutls 或缺 winpthreads，`tools/build_win64_rt.sh:32-38` 的 clang 回退逻辑要恢复并补 Linux 交叉路径。本机验证基于 GCC 16.2.0 `posix-seh`。
6. **seed/离线约束**：干净主机首次需下载 `win64_seed_url`（`seed.lock:9`，2026-12-26 的 release）；离线缓存缺失时 `build.py:73-77` 直接退出；升级 seed 会改变 `parallel.py` 的 `PRE_TLS_SEEDS` 判定与归档要求。
7. **Linux 交叉一致性**：`cross-win64` 用 Linux 编译器交叉，种子需支持 win64 `asm`；Wine 下 `verify_win64.py --wine` 只覆盖固定点，不替代原生 gate（`check_win64_target.sh:59-77` 仅 15 个用例）。
8. **构建脚本腐化**：`tools/build_win64_rt.sh` 与 CMake 规则双轨，恢复后须单点化，否则独立调用者会产出缺符号归档。

---

## 3. 方案 B：正式降级为 `win_min` 有限验收

先明确一个硬事实：`rt_win_min.o` 只有 56 个全局定义符号（`runtime/win_min/rt_win_min.c` 全文 411 行，只覆盖打印/静态串/基础字符串与最小 list、无异常/GC/模块导入等），而旧完整归档有 1,729 个全局定义符号。**用 `rt_win_min.o` 无法链接出 `pyadamas.exe` 编译器本体**（编译器需要 file/os/json/re/exception 等完整运行时）。因此方案 B 的实质是：**放弃在干净 Windows 主机从源码重建 Win64 编译器**，把 `--win64` 降级为"对既有/发布的 `pyadamas.exe` 做 `win_min` 能力边界内的最小验收"（或直接退役 `--win64`）。

### 3.1 必须改动的点（清单）

**构建/引导**
- `CMakeLists.txt:147-176`：保留 `pyadamas_rt_win_min`，删除 `_pa_target_win64` 的 `ALL` 依赖假设；`172-176` 警告改为正式说明；`install` 不再声称安装 full runtime。
- `bootstrap/build.py:300-302`：win64 分支不再要求 `rt_win64_full.a`（否则干净主机连 link 阶段都进不去）；需决定 win64 `compiler` target 是禁用（推荐）还是改用 `rt_win_min.o`（不可行，见上）。
- `bootstrap/parallel.py:148-154,164-179`：`win64_runtime()` 删除或改为显式拒绝（`ValueError("Win64 self-build retired")`）；`link` 不再传 `rt_win64_full.a`。
- `bootstrap/runtime_selfhost.py` / `runtime_selfhost_build.py`：保持 Linux 专用；`main()` 的平台拒绝维持现状即可（无需改），文档标注 Win64 不适用。

**gate / 验证**
- `bootstrap/gate.py:928-930`：`build_targets("win64")` 从 `["compiler","pyadamas_rt_win64"]` 改为仅 `["pyadamas_rt_win_min"]` 或空。
- `bootstrap/gate.py:789-920`：`verify_win64` 去掉 `runtime_path = directory/"rt_win64_full.a"`（`:797`）与 sha 校验（`:798-799,898`）；删去依赖完整运行时的 lane：`fixedpoint`（`:167`，`verify_win64.py:49` 无归档不可用）、`O0`/`O2`（`win_corpus.py:405` 默认取 `rt_win64_full.a`）、`win_smoke`（`win_smoke.py:85` 强制 `PYADAMAS_WIN64_RT=rt_win64_full.a`，28 个用例超出 win_min 能力）、`ctest` 中依赖完整运行时的 3 项；`gate-win64.json` 的 `rt_sha256` 改为 `rt_win_min.o` sha 或删除字段（`tools/win_corpus.py:326`、`gate.py:905`、`tests` 断言需同步）。
- `bootstrap/verify_win64.py`：整体停用（或改为 `--win64` 跳过并输出 `passed:false, reason:win_min-only`）。
- `bootstrap/win64_tasks`（`gate.py:142-175`）只保留 `layout`/`test_win_corpus` 等纯逻辑 lane；`test_build.py:17-21`、`test_gate.py:130` 同步更新期望值。
- 新增 win_min 最小验收脚本（建议 `tools/win_smoke_min.py` 或让 `check_win64_target.sh` 断言 win_min 覆盖的 `scalar_ops_strings.py` 等子集）：编译 `pyadamas.exe` 不可得时，只能针对发布的编译器可执行文件 `build --target=win64`，并强制 `PYADAMAS_WIN64_RT=<path>/rt_win_min.o`；注意 `src/backend/abi.py:117-118` 的查找顺序是 `rt_win64_full.a` → `rt_win_min.o`，若同目录残留旧 `rt_win64_full.a` 会被优先使用，必须在验收中显式指定/清理。

**CI / 发布**
- `.github/workflows/selfhost.yml:128-214`（`windows` job）：删除 `cmake --build build/win` 全量构建与 `gate.py --win64`；改为只构建 `pyadamas_rt_win_min` 并对 seed/发布 exe 做 win_min smoke；移除 `build/win/bootstrap/build.json`/`win64-fixedpoint.json`/`gate-win64.json` 证据上传（`:204-214`）。
- `selfhost.yml:216-259`（`cross-win64`）：删除 `cmake --build build/native --target pyadamas_rt_win64` 与 `PYADAMAS_WIN64_RT=build/native/rt_win64_full.a`；`check_win64_target.sh:50,80` 的"全运行期链接"和"缺运行时必须失败"断言改为针对 `rt_win_min.o`（`abi.py:117-118` 回退路径会改变报错）或由显式 `PYADAMAS_WIN64_RT` 驱动。
- `.github/workflows/release.yml:114-230`：`windows` job 不再 `cmake --build build/win`（`make_release_win.py:27-33` 要求 `build/win/bootstrap/build.json` 与 `pyadamas.exe` 匹配——要么改为打包预置种子/上一版本 exe 并记录来源，要么停止发布 Windows 原生包）。`release.yml:190` 的 `gate.py --win64` 删除。
- `tools/make_release_win.py`：需同步去掉"native CMake build"前置假设或改为接受 `--seed-exe`；`tools/compile_suite.py:206`、`table_suite.py:580`、`multilang_bench.py:269`、`tools/win_corpus.py:405`、`tools/win_smoke.py:85` 的 `rt_win64_full.a` 名称改为 `rt_win_min.o` 或显式参数。
- `tools/config_registry.def:205-206`：`PYADAMAS_RT_WIN64_FULL_OBJ` 标记为 retired（当前已是 `stale` 描述），`RT_WIN64_MIN_OBJ` 改为唯一 Win64 运行时。

**文档**
- `docs/development/testing.md:61`（删除"requires a full rt_win64_full.a; target retired and must be restored"并改写 7 lane 清单）、`:70`（1022 全量语料与 `rt_win64_full.a` sha 校验描述）、`:193`（`check_win64_target.sh` 与 `pyadamas_rt_win64` 交叉步骤）。
- `docs/reference/targets.md:15,37-38,60-77`（PE32+ 链接说明、构建产物、交叉命令）。
- `bootstrap/README.md:494`（`--target pyadamas_rt_win64`）、`:552`（`--runtime build/win-cross/rt_win64_full.a`）。
- `tools/README.md:600,628,635`（`rt_win64_full.a` 默认值、`build_win64_rt.sh` 说明）。
- `CHANGELOG.md` 与 `README.md` 中 Windows 支持矩阵需改写为"Windows 仅 win_min 有限支持 / 需要预置编译器"。

### 3.2 会失去的能力证明

- **干净主机可复现构建**：Windows 上无法从源码构建 `pyadamas.exe`，只能依赖已发布二进制或旧 seed；`build/win` 的 `build.json` 与 `gate-win64.json` 不再能证明当前提交可构建。
- **Win64 三代固定点**：`verify_win64.py`（22 单元、`stage2==stage3` 对象与 PE 字节相等）完全消失，无法证明 Win64 后端/编译管线自举一致。
- **Win64 全量语义语料（O0/O2，1,022 文件）**：异常、生成器、异步、GC、文件/网络/子进程、datetime、re、json 等 PE 实跑证据全部丢失。
- **硬件 ABI/运行时一致性**：`check_win64_target.sh` 的 COFF asm/`-c`/PE32+ 链接/缺运行时失败/（可选 Wine）实跑，以及 `win_smoke` 60 项、CTest 3 项、`tools/table_suite.py` 的 Win64 表驱动测试都无法运行。
- **与 Linux `rt.o` 的 ABI 平行性**：`runtime_selfhost.py:999-1003` 的导出/导入集合相等证明不再有 Win64 对应物；`rt.o` 侧的 1,729 符号契约在 Windows 侧无从核对。
- **发布物可信链**：`make_release_win.py` 的"manifest sha == exe sha + 解包运行 math/calendar/urllib 示例"（依赖完整运行时）无法执行，发布包只能做静态抽查。
- 仍保留的只有：win_min 能链接的 hello/scalar/基础字符串与 list 级 `win_min.o` 构建，以及 `layout`/`test_win_corpus` 等不依赖运行时的静态 lane——**基本不能证明 Win64 运行时可用性**。

---

## 4. 工作量 / 风险排序与建议

| 阶段（方案 A） | 内容 | 规模 | 风险 | 说明 |
|---|---|---|---|---|
| P0 | CMake 恢复 16 个 C 对象 + 归档脚本骨架；删警告、恢复 `pyadamas_rt_win64`/install/`_pa_compiler_rt_dep` | 小（1–2 天） | 低 | 16 个源已实测零警告编译；缺的是自举模块，归档仍不完整 |
| P1 | `win_shim` 补齐 POSIX 符号（iconv/clock/localtime_r/statvfs/sysconf/realpath/setenv/memmem/errno_location/dladdr/_Unwind_* 等） | 中（3–5 天） | **高**（语义偏差、`debug_finish`/`diag_finish` 回溯） | 建议先按"模块 → 外部符号"清单逐个补，配最小 C 单元测试 |
| P2 | `runtime_selfhost_modules.py` COFF 版 `module_assembly`（.seh 边界、`.rdata`、bss/weak、FORBIDDEN_REFS） | 中（3–4 天） | 高 | 已有 51 个模块可逐个 `asm --target=win64` 回归（实测单个成功） |
| P3 | `runtime_selfhost.py` COFF 版 `leaf_assembly`/`pointer_metadata`/符号解析/导入白名单/objcopy-ld 验证 | 大（5–8 天） | 高 | 工作量集中点；先做 2–3 个代表性叶（`int_bits`、`reductions`、带指针的 `rt_kv` 类）再铺开 |
| P4 | 验证闭环：Win64 符号快照、`verify_win64` 固定点、`gate.py --win64` 全 lane、`cross-win64`、`build_win64_rt.sh` 单点化 | 中（3–5 天） | 中 | 复用现有 gate 基建，主要是等 P1–P3 产出 |
| P5 | 可选：恢复 Windows CTest 3 项、Wine 交叉验收、`rt_win64_seed.a`（仅旧 seed） | 小（1–2 天） | 低 | 可后置 |

**排序建议**：先做 P0（立即让"干净主机缺少构建目标"变成显式产物）+ P1/P3 并行可行性探针（各挑 2–3 个代表样本打通 `asm --target=win64` → COFF 后处理 → 链接进临时归档 → 用 `check_win64_target.sh` 的用例实跑），确认路径后再铺开 51 模块 + 19 叶源。若 P1 的 `_Unwind_*`/`iconv`/SEH 回溯在 2–3 天内无法给出可信实现，再评估方案 B（并明确向用户说明"Windows 将不再是可自举平台"）。

**建议选择**：**方案 A 分阶段执行**，但短期内保留方案 B 作为实际止血：在 P1–P3 完成前，不要删除旧 `build/win/rt_win64_full.a` 之外的任何参考物，也不要让 `gate.py --win64` 继续把旧归档当作当前提交证据（应在 `gate.py:797` 增加"归档早于源码/提交"的时间或 sha 来源校验，至少在报告中标明 `runtime_stale=true`）。最大障碍是 **P1（POSIX 符号补齐）与 P3（ELF→COFF 汇编后处理）**，而不是 CMake 或 seed；seed 已验证可生成 Win64 内核对象。
