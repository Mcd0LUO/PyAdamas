# 目标平台支持矩阵（x86-64 SysV / Win64）

> 状态（2026-11-29，0.739）：**x86_64-sysv 完整**；**x86_64-win64 对象级可用 + hello/基础用例可链接运行（rt_win_min）**
> （asm → COFF、`build -c` → COFF、`build` → PE32+ .exe；5 个基础用例在 Wine 下输出逐字节一致）；
> 完整运行期（容器/类/异常/生成器）未移植，缺运行期时显式拒绝而不是产出假 ELF。

## 1. 矩阵

| 能力 | x86_64-sysv（Linux） | x86_64-win64 |
|---|---|---|
| 代码生成（调用约定/影子空间/寄存器池） | ✅ | ✅（`--target=win64`） |
| `asm` 模式输出 | ✅ ELF as | ✅ COFF as（0.738 起 80/80 抽样可汇编） |
| `build -c/--compile-only` | ✅ ELF .o | ✅ COFF .o（交叉 gcc/as） |
| 链接可执行文件 | ✅ | ✅ PE32+（rt_win_min 最小运行期） |
| 运行基础程序 | ✅ 606 用例 | ✅ 01/02/03/05/06 在 Wine 下逐字节一致（0.739） |
| 容器/类/异常/生成器 | ✅ | ❌（`rt_win_min` 未实现，链接期报未定义符号） |
| 零开销异常/CFI/traceback | ✅ | ❌（`gnu_cfi=false`，走保守路径） |
| net / vthread 运行期 | ✅ | 桩：运行期 panic（Winsock/mmap 未移植） |

## 2. 用法

```bash
# 1) 只发汇编（人看/集成到自家工具链）
build/lead/pyadamas asm --target=win64 foo.py > foo.s
x86_64-w64-mingw32-as -o foo.obj foo.s

# 2) 编译到目标文件（多模块程序也可；入口对象写 -o，其余模块对象留在模块缓存里）
build/lead/pyadamas build --target=win64 -c foo.py -o foo.obj

# 3) 直接链接 .exe（需要 mingw 构建的 rt_win_min.o；CMake 自动构建）
build/lead/pyadamas build --target=win64 foo.py -o foo.exe
WINEDEBUG=-all wine foo.exe

# 4) 交叉工具链不在 PATH 时用环境变量指定
PYADAMAS_CROSS_CC=/opt/mingw/bin/x86_64-w64-mingw32-gcc build/lead/pyadamas build --target=win64 -c foo.py -o foo.obj
```

`--target=win64` 未配 `-c` 时会直接报错：

```
error: target 'x86_64-win64' 目前只支持 -c/--compile-only（产出 COFF 对象）；
       链接需要 Windows 运行期（尚未移植）。
```

## 3. 0.739：rt_win_min 最小运行期（链接 + Wine 实跑）

`runtime/win_min/rt_win_min.c`：只实现**基础子集**，目标是把 hello-world 级程序真正跑起来。

- 打印：`pa_print_str/i64/f64/bool/none/sep/end`（float 用「最短往返」近似 CPython repr）；
- 字符串：静态字面量（RC 头 32B / PyAdamasStr 40B 与主运行期逐位一致）、`str_concat`、
  `str_from_i64/f64/bool/none`、`fmt_i64/str/f64`（无 spec 的常见路径）、下标/比较；
- RC/GC：静态对象永生、堆字符串 RC 递增/归零释放；GC 与容器/类/异常**未实现**；
- 控制台：构造期把 stdout/stderr 切二进制模式，消除 Windows CRLF，保证与 Linux 输出逐字节一致。

链接由编译器驱动完成：目标非 SysV 时用交叉 gcc + `rt_win_min.o`（CMake 在检测到
`x86_64-w64-mingw32-gcc` 时自动构建）；`run --target=win64` 自动用 `wine` 启动。

**实测（2026-11-29）**：`01_basics / 02_control / 03_functions / 05_strings / 06_operators`
五个用例在 Wine 下 stdout 与测试文件 `# --- expect ---` **逐字节一致**；闸门 `win64_target`
同时校验 asm(8)/build -c(3)/链接 PE32+/wine 实跑(5)/缺运行期报错。

## 4. 0.738 修了什么（对象级可用性）

1. **Win64 只有 4 个整型实参寄存器**：元组/list_new_filled 快路径按 SysV 的 6 个
   `arg_reg_i(4/5)` 越界读到相邻 ABI 表的垃圾，发出 `movq $0, %xmm0` 这类非法指令。
   新增 ABI 感知的 `emit_int_arg_imm` / `emit_int_arg_copy`（超出寄存器写调用者出参区），
   并让快路径在「元素个数 > 整型实参寄存器数 - 2」时回退通用路径。
2. **ELF 专用汇编指示符**：`.pushsection/.popsection`（scan mask 只读区）与 `.hidden`
   （导出 vtable/方法符号）COFF as 不认识。非 ELF 目标改成 `.section .rdata` + 回 `.text`；
   `.hidden` 只在 `gnu_cfi`（ELF）下发，COFF 只发 `.globl`。
3. **构建流水线**：非 ELF 目标的模块汇编改走交叉 gcc（默认
   `x86_64-w64-mingw32-gcc`，可用 `PYADAMAS_CROSS_CC` 覆盖）；新增 `-c/--compile-only`
   （入口模块对象复制到 `-o`）；链接路径对非 SysV 目标明确拒绝。

**实测（2026-11-29）**：`tests/run` 前 80 个用例，`asm --target=win64` 经 mingw as 汇编：
修复前 **37/80** → 修复后 **80/80**；`build --target=win64 -c` 产 COFF：**80/80**（含 stdlib
多模块与 net/vthread 用例）。闸门新增 `win64_target` 步骤（8 个 asm 抽样 + 3 个 build -c +
链接拒绝断言；交叉工具链缺失时 SKIP）。

## 5. 限制与下一步

- **运行期只移植了基础子集**：容器/类/异常/生成器/多数格式化仍缺（链接期会报未定义符号）；完整 `runtime/` 是 POSIX C（unistd/mmap/pthread/elf/`_Unwind`），Windows 需要
  Winsock/`VirtualAlloc`/SEH 版本；当前 `rt_net.c`/`rt_vthread.c` 有明确 panic 桩，
  保证链接前就能看到「不支持」而不是静默错。
- **异常/回溯**：Win64 走 SEH 才是正路，当前生成器关闭 CFI/LSDA；零开销异常在该目标上
  语义受限（这也是链接前就要求显式 `-c` 的原因之一）。
- **下一步（目标链「win平台target可用性修复」继续）**：① 用 mingw 构建一个
  `rt_win_min`（stdout/exit/int/str/RC 核心），打通 hello world 级 `.exe`；② 逐步扩到容器/
  traceback；③ `-c` 支持把全部模块对象输出到目录（`--out-dir`）；④ CI 里跑交叉汇编闸门。
