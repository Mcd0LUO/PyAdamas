# 目标平台支持矩阵（0.738–0.842 历史记录）

> **归档说明（2026-12-19）**：本文是 0.738–0.842 期间逐版本的 Win64 移植记录（C++ 时期与原生自举早期），其中 `build/lead` 等路径已不存在；当前目标状态、构建与验证见 [docs/targets.md](../targets.md)。

> 原状态（2026-11-29，0.742）：**x86_64-sysv 完整**；**x86_64-win64 已接完整运行期**：前 84 个基础用例 Wine 下 70 个逐字节一致
> （asm → COFF、`build -c` → COFF、`build` → PE32+ .exe；5 个基础用例在 Wine 下输出逐字节一致）；
> 完整运行期（容器/类/异常/生成器）未移植，缺运行期时显式拒绝而不是产出假 ELF。

## 1. 矩阵

| 能力 | x86_64-sysv（Linux） | x86_64-win64 |
|---|---|---|
| 代码生成（调用约定/影子空间/寄存器池） | ✅ | ✅（`--target=win64`） |
| `asm` 模式输出 | ✅ ELF as | ✅ COFF as（0.738 起 80/80 抽样可汇编） |
| `build -c/--compile-only` | ✅ ELF .o | ✅ COFF .o（交叉 gcc/as） |
| 链接可执行文件 | ✅ | ✅ PE32+（rt_win_min 最小运行期） |
| 运行基础程序 | ✅ 606 用例 | ✅ 前 84 个基础用例中 70 个在 Wine 下逐字节一致（0.742） |
| 容器/类/异常 | ✅ | ✅（完整运行期静态库；生成器/异常返回路径 7 例仍崩，见 §4） |
| 零开销异常/CFI/traceback | ✅ | ❌（`gnu_cfi=false`，走保守路径） |
| net / vthread 运行期 | ✅ | 桩：运行期 panic（vthread 的 mmap/CFI 未移植；net 走 Winsock 待接线） |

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

## 4. 0.742：完整运行期（rt_win64_full.a）—— 大多数基础用例真跑

0.739 的 `rt_win_min` 只是 hello-world 级；0.742 把**真正的运行期**（`runtime/*.c`）用 mingw 交叉编译成静态库，链接时优先使用它：

- `runtime/rt_internal.h` 已有平台适配层（poll/winsock、目录、时间、`pa_win_setjmp`），本轮补齐：
  `<stdbool.h>`、`PA_C_SETJMP/PA_C_LONGJMP` 统一宏（MinGW `_setjmp` 是两参数、msvcrt `longjmp` 走 SEH）、
  `rt_del.c` 的 setjmp 调用、COFF weak 符号（`pa_has_del_classes` 在 Win64 用普通定义）、
  GC 后台标记线程（Win64 关闭，走纯增量）、`rt_win32_init.c`（stdout/stderr 二进制模式，消 CRLF）。
- CMake 检测到 mingw 时构建 `rt_win64_full.a`（`tools/build_win64_rt.sh`，除 `rt_os.c` 外的 runtime 全量，并行 + 时间戳增量；R38b 起交叉编译经 ccache，新 build 目录/新 worktree 命中共享缓存，该边 11.8–16.1 s → 0.24–0.48 s，见 `compile-speed.md` §26）；
  `build --target=win64` 用 `-u pa_win32_init` 拉入初始化对象，`-lws2_32` 链 Winsock。
- **wasm 之外的真实 API 生成代码在 Win64 上首次大规模跑通**：`rt_vthread`/`rt_net` 仍是显式 panic 桩，
  `rt_os.c`（目录/文件系统）尚未移植，`rt_time` 的 `strptime` 未实现 —— 相关用例暂不纳入。

**实测（2026-11-29，Wine 10）**：`tests/run/` 前 84 个基础用例中 **83 个通过**（与 expect 逐字节一致），
仅 `86_popen` 失败（依赖 subprocess，尚未移植）。0.743 修掉两个真实 Win64 ABI bug：

1. `pa_any_*_t` 返回的 16 字节 `{i64,i64}` 在 Microsoft ABI 下走**隐藏指针返回**，
   生成代码读 `%rax/%rdx` 拿到垃圾（`send()` 二次恢复时把 status 写成 3 → 访问违例）；
   修法：`runtime/rt_win_abi.c` 的 `*_win` 包装 + 全局双槽；
2. cimport 实参落点仍按 SysV「整数/浮点各自计数」，Win64 必须按位置占寄存器
   （前 4 个；浮点用 xmm0-3）——修后 `98_cimport_buffer` 从输出不一致转为通过。

闸门 `win64_target` 实跑 12 例（含 dict / 异常 / f-string / JSON / bytes）并与 expect 逐字节比对。
## 5. 0.738 修了什么（对象级可用性）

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

## 6. 限制与下一步

- **运行期只移植了基础子集**：容器/类/异常/生成器/多数格式化仍缺（链接期会报未定义符号）；完整 `runtime/` 是 POSIX C（unistd/mmap/pthread/elf/`_Unwind`），Windows 需要
  Winsock/`VirtualAlloc`/SEH 版本；当前 `rt_net.c`/`rt_vthread.c` 有明确 panic 桩，
  保证链接前就能看到「不支持」而不是静默错。
- **异常/回溯**：Win64 走 SEH 才是正路，当前生成器关闭 CFI/LSDA；零开销异常在该目标上
  语义受限（这也是链接前就要求显式 `-c` 的原因之一）。
- **下一步（目标链「win平台target可用性修复」继续）**：① 用 mingw 构建一个
  `rt_win_min`（stdout/exit/int/str/RC 核心），打通 hello world 级 `.exe`；② 逐步扩到容器/
  traceback；③ `-c` 支持把全部模块对象输出到目录（`--out-dir`）；④ CI 里跑交叉汇编闸门。

## 7. Win64 结构体剩余用例的根因（0.755 分析）

`107_cstruct_byval`/`108_structabi`/`324_struct` 在 Wine 下仍不一致，根因不是寄存器分配，而是
**LLP64 与 LP64 的 C 类型宽度差异**：Windows 的 `long`/`unsigned long` 是 32 位，而 `.cpya` 的
结构体/函数声明按 LP64 写（例如 `ldiv_t` 两个字段都声明成 PyAdamas `int`=8 字节，C 侧实际是
两个 4 字节字段，整个结构 8 字节而非 16 字节），于是“结构大小/返回类”判断整体错位。

正确修法（下一轮）：让 cimport 的类型宽度与结构布局 **按目标 ABI 取值**——`long`/`unsigned long`/
`size_t`/`intptr_t` 等在 win64 下取 4/8 字节并映射到对应 CKind，`.cpya` 里的 `int` 保持
PyAdamas 语义但 C 边界的 `long` 明确按平台解释；不要在 ABI 适配层（cffi/寄存器放置）硬编码。
`368_cimport_fixed_width` 的 u64 截断同源（测试的 C 声明里混用 `long` 宽度）。


## 8. cimport 的 LLP64 边界（0.841 实测）

`--target=win64` 下 `.cpya` 的 C 类型宽度仍是 **LP64 口径**（`int`/`long`/`int64` 都按 8 字节、`uint64/ulong` 按 8 字节）。这与 Windows C 的 LLP64（`long`=32 位）不同，属于**已知限制**：

- 对固定宽度类型（`int8/int16/int32/uint32/int64/uint64/ptr`）没有问题；
- 依赖 `long`/`unsigned long` 宽度的 Windows 结构体，请在 `.cpya` 里显式写 `int32`/`uint32`；
- 四个按 LP64 语义写的语言/运行期测试在 cross-run 到 Wine 时会输出不同（但**不再崩溃**）：
  `107_cstruct_byval`（long 字段读 0）、`108_structabi`、`324_struct`（double 字段错位）、
  `368_cimport_fixed_width`（`unsigned long` 显示 32 位）；这些用例只在 Linux 套件里跑，
  win64 闸门只跑 12 个平台无关基础例。
- 后续若要真正支持 Windows C 头，需要给 `CType` 增加 `Long/ULong` 并按目标 ABI 取宽（布局 + 返回值符号扩展）。


## 9. LLP64 支持（0.842 落地）

`pyadamas [--target=win64] cdecl <h.h> -o out.cpya` 现在按**目标 ABI** 生成 `long`/`unsigned long` 的宽度：

- LP64（Linux/macOS）：`long` → `int`（8 字节，既有行为不变）；
- LLP64（Windows x64）：`long` → `int32`、`unsigned long` → `uint32`；
- `long long` / `int64_t` / `uint64_t` / 指针宽度不受影响。

实测：`struct S{long a;int b;unsigned long u;}` 的 `sizeof` 在 Linux gcc / mingw 分别是 24 / 12，
PyAdamas 在 host / win64 下同样得到 24 / 12；`add_long`、`neg_long`、`make_s`、`get_a/b/u` 的
端到端输出两边一致（`42 / -5 / -7 300 4294967295`）。

手写 `.cpya` 不受自动降宽影响：跨平台结构体请显式写 `int32`/`uint32`。
