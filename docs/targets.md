# 目标平台支持矩阵（x86-64 SysV / Win64）

> 状态（2026-12-26，0.953.2 工作树）：`x86_64-sysv`（Linux）与 `x86_64-win64`（原生 Windows / MinGW-w64）均已接入完整后端与运行期；Win64 支持原生构建与运行、交叉生成 `.exe`、M>1 并发以及网络与虚拟线程。
> 逐版本移植记录已归档：[targets-0.738-0.842.md](archive/targets-0.738-0.842.md)；C++ 时期的移植上下文见 [win-port-context-cpp.md](archive/win-port-context-cpp.md)。

## 1. 矩阵

| 能力 | x86_64-sysv（Linux） | x86_64-win64（Windows） |
|---|---|---|
| 代码生成（调用约定/影子空间/寄存器池） | ✅ | ✅（`--target=win64`；Windows 原生构建默认目标） |
| `asm` 模式输出 | ✅ ELF as | ✅ COFF as |
| `build -c/--compile-only` | ✅ ELF `.o` | ✅ COFF `.o` |
| 链接可执行文件 | ✅ ELF | ✅ PE32+（链接 `rt_win64_full.a`） |
| 运行期（容器/类/异常/生成器/JSON/正则/标准库） | ✅ | ✅（完整运行期静态库 + `runtime/win_shim/` 平台适配） |
| 零开销异常 / CFI / traceback | ✅（Itanium LSDA + 自制 personality） | 走 setjmp 降级路径（`gnu_cfi=0`）；未捕获回溯的 CFA 经 SEH `_Unwind_Backtrace` 查询 |
| M:N 并发 / vthread / net | ✅ | ✅（`PA_MT_TLS` 原生 TLS；M=1 默认，M>1 走 per-M 堆无 GIL；net 基于 Winsock2） |
| 生成程序 ASan（`--asan`） | ✅ | ❌（TargetSpec `asan_ok=0`） |
| Linux → Win64 交叉 | — | ✅（需 MinGW-w64；交叉运行期要求工具链支持原生 TLS，如 Debian mingw-w64 GCC 14 的 emutls 会缺 `temp_len` 等 TLS 符号；CI `cross-win64` job） |

## 2. 构建与验证（Windows x86_64）

依赖：CMake 3.28+、Ninja、MinGW-w64 GCC、Python 3.10+（本机 `--win64` 闸门/单测需 3.14+，见 [testing.md](testing.md)；CI 使用 MSYS2 UCRT64 工具链）。

```powershell
cmake -S . -B build/win -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build/win -j 4
.\build\win\pyadamas.exe --version
ctest --test-dir build/win --no-tests=error --output-on-failure
python tools/win_smoke.py build/win/pyadamas.exe
python bootstrap/verify_win64.py build/win --cc (Get-Command gcc.exe).Source
```

- 构建产物包括 `pyadamas.exe`、最小运行期 `rt_win_min.o`、完整运行期 `rt_win64_full.a`，以及供 pre-TLS 种子过渡的 `rt_win64_seed.a`。
- 原生 Windows 的 CTest 除运行期测试和 `pyadamas_compiler_smoke` 外，还注册 `pyadamas_value_and_handoff` 与 `pyadamas_register_liveness`。单项超时和完整验收见 [Win64 验收](testing.md#原生-windows---win64-验收不需要-wsllinux)。
- `bootstrap/verify_win64.py` 以当前编译器为 stage1，在新目录逐代生成 stage2/stage3，要求每代 22 个单元零缓存命中且两代对象与 PE 摘要一致，报告写入 `build/win/bootstrap/win64-fixedpoint.json`。
- `tools/win_smoke.py` 覆盖 `-O0/-O2` 构建、参数/退出码、UTF-8 路径与换行、以及一批行为用例（与 expect 或 CPython 逐字节比对）。

## 3. `--target=win64` 用法

```bash
# 只发汇编（COFF as）
pyadamas asm --target=win64 foo.py > foo.s
x86_64-w64-mingw32-as -o foo.obj foo.s

# 只编译成目标文件（COFF）
pyadamas build --target=win64 -c foo.py -o foo.obj

# 直接链接 PE32+ .exe（需要 rt_win64_full.a；Linux 上可用 wine 运行）
pyadamas build --target=win64 foo.py -o foo.exe

# 交叉工具链不在 PATH 时用环境变量指定
PYADAMAS_CROSS_CC=/path/to/x86_64-w64-mingw32-gcc pyadamas build --target=win64 -c foo.py -o foo.obj
```

- 工具链与运行期环境变量：`PYADAMAS_CROSS_CC`（非默认目标 gcc）、`PYADAMAS_WIN64_AS`、`PYADAMAS_WIN64_RT`（完整运行期静态库路径，也接受 `PYADAMAS_WIN64_RT_A`；未设置时在编译器所在目录、上级目录、`lib/pyadamas`、`share/pyadamas/lib` 与 cwd 下找 `rt_win64_full.a` / `win64/rt_win64_full.a`，回退 `rt_win_min.o`）。
- 缺少运行期对象时链接明确报错（`缺少 Win64 运行期对象`），不会静默产出假产物。
- Linux 上先构建交叉运行期：`cmake --build build/native --target pyadamas_rt_win64`；再用
  `PYADAMAS_BIN=build/native/pyadamas PYADAMAS_WIN64_RT=build/native/rt_win64_full.a bash tools/check_win64_target.sh` 做 asm/`build -c`/链接/PE 检查（无 MinGW 或 wine 时相应步骤 SKIP）。该检查不在本机 `gate.py`/`checkall.sh` 验收链内，由 CI 的 `cross-win64` job 运行。

## 4. 已知边界

- **异常**：零开销异常只在 `gnu_cfi` 目标发射，Win64 仍走 setjmp 降级路径；SEH 展开用于未捕获回溯的 CFA 查询。
- **ASan**：`--asan` 仅适用于 SysV 目标；Windows 上可用的内存诊断开关是 `PYADAMAS_CANARY`（无 mmap guard page）。
- **cimport 的 LLP64 边界**：`cdecl` 按目标 ABI 生成 `long`/`unsigned long` 宽度（LP64 为 8 字节，LLP64 为 `int32`/`uint32`）；手写 `.cpya` 跨平台请显式写 `int32`/`uint32`，固定宽度类型不受影响。
- **测试覆盖**：部分 POSIX-only / LP64 / symlink / OpenBLAS / libcurl 用例在 Win64 语料中跳过或标记。2026-12-26 重建 Windows 原生产物后 `python bootstrap/gate.py --win64 --no-build` 实测（jobs=16）：`failed=[]`、`fixedpoint_passed=true`、总耗时 61.37s；O0/O2 均为 `selected=939, ok=921, skipped=18, failed=0`（`posix-only` 11、`symlink-privilege` 3、`requires-openblas` 2、`requires-curl` 2），CTest 7/7、`win_smoke` 60/60；详见 [testing.md](testing.md)。
