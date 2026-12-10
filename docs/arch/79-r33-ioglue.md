# 79 — R33 自举 stage2 运行期 I/O：native 子集 open/ord/chr/argv/str 数据面（e2e 10/10）

> 基线 `cb580ee8`，worktree `p41-ioglue`（分支 `p41-ioglue`），2026-12-11。
> stage0 = 主仓库 `build/lead/pyadamas`（唯一构建者，本轮**未构建 C++ 编译器**）。
> 改动面：`selfhost/pa_compiler.py` native 后端（+683/−62 行）、新测试 `tests/selfhost/io_cases/`、
> 新脚本 `tools/selfhost_io_e2e.sh` 与 `tools/selfhost_gap_census.py`、3 个既有负例随能力扩展替换。
> 未改 `runtime/`、`src/`、`lower.py`、`asm.py`；canonical 路径行为不变（I/O 构造继续 fail-closed）。

## 0. 结论（先看这个）

| 目标 | 结果 |
|---|---|
| 运行期 I/O 子集 e2e | ✅ **10/10**：stdout 与 CPython 逐字节一致、退出码一致；两次发射 `.s` 逐字节相同（确定性 10/10） |
| `--mode=auto` 回退 | ✅ **10/10**：canonical 拒绝后回退 native，产物 `.s` 与 native **逐字节相同**、运行结果相同 |
| canonical fail-closed | ✅ **10/10**：`--mode=canonical` 对 10 个 I/O 用例全部 rc=2 且**零产物**（`.s`/`.s.ir` 都不留） |
| 新增负例 fail-closed | ✅ **3/3**：`write()` 返回值、`read(size)`、`'b'` 二进制模式均 rc=2 零产物 |
| stage0 交叉校验 | ✅ **10/10**：同一 pa 源码 `stage0 build -O0` 运行也等于 CPython（用例本身是合法 pa） |
| 既有回归（自举 harness） | ✅ e2e **36/36**、负例 **25/25**（3 个负例因本轮能力扩展按新边界替换，总数不变） |
| canonical 逐字节回归 | ✅ `selfhost_asm_diff.sh --canonical`：**73/73** IR+asm 逐字节、运行等价 73/73，合计 **53800 行 asm** |
| 8 个 selfhost 模块探针 | ✅ 仍 **8/8 fail-closed**（rc=2、0 字节产物）；`lexer.py` 首个 blocker 从 R31 的 `import sys` 前进到 **`ClassDef(Lexer)`** |

**一句话**：stage2 的「第一优先缺口」（编译器第一件事：读源码、写 .s）在 **native 路径已闭合**——
pa 写的程序现在能读文件/写文件/读 argv/ord/chr/str 数据面，且与 CPython 逐字节对齐；剩余到 stage2
的墙是**类/self 数据面（lexer.py 第一墙）**与 **u64/bytes/异常/f-string/dict**，canonical 的 byte-identical
扩窗不在本轮范围（见 §6）。

## 1. 新增子集与 runtime ABI

native 后端不做 RC（R29 既有口径），全部走 runtime 现有导出符号（`rt.o`），不新增 runtime C 代码。
和 stage0 的 ABI 对照（IR `call.rt` 参数顺序 == SysV 寄存器顺序）：

| 构造 | 发射的调用 | 备注 |
|---|---|---|
| `sys.argv`（`list[str]`） | `pa_sys_argv()` | main 序言新增 `pa_sys_set_args(argc, argv)`（R32 的惰性构表口径）；顺序/长度与 CPython 一致，argv[0] 是二进制路径（pa 口径，与 stage0 相同） |
| `import sys` | 无（名字声明） | 只放行 `import sys`；其它 import / `from-import` 继续 fail-closed |
| `sys.exit(x)` | `pa_sys_exit(x)` | 无返回；`sys.stderr.write` 走文件对象 |
| `sys.stdout` / `sys.stderr` | `pa_sys_stream(1/2)` → `file` | 与 print 共用同一 C `FILE*`，顺序一致 |
| `open(path[, mode], encoding=, newline=, errors=)` | `pa_file_open(path, -1, mode, -1, nl, 1)` | mode 必须是**字符串字面量**且不含 `b`（bytes 不在子集）；encoding 只接受 utf-8；newline 映射 0/1/2/3/4；errors 只接受 strict |
| `f.read()` / `f.readline()` | `pa_file_read(f, -1)` / `pa_file_readline(f, -1)` | 带 size 的读 fail-closed（CPython 按码点、runtime 按字节） |
| `f.write(s)` | `pa_file_write(f, s)` | **只允许语句形式**：runtime 返回字节数、CPython 返回字符数，值语义不复刻 → 赋给变量/print 均 rc=2 |
| `f.close()` / `f.flush()` | `pa_file_close` / `pa_file_flush` | |
| `ord(s)` / `chr(i)` | `pa_ord` / `pa_chr` | 码点语义（UTF-8），与 stage0 一致 |
| `s[i]` | `pa_str_char_at(s, i)` | 负下标/越界由 runtime 抛（退出码与 CPython 同口径的最外层行为） |
| `s[a:b:c]`、`xs[a:b:c]` | `pa_str_slice` / `pa_list_slice` | 缺省边界用 INT64_MIN 哨兵（stage0 lower 的 kNone 口径），`s[::-1]` 已验证 |
| `s == t` 等 6 种比较 | `pa_str_eq` / `pa_str_cmp` | 字典序 `<` 走 `cmpq $0` + setcc |
| str 方法（20 个） | `pa_str_method(self, op, a0, a1, a2)` | op 号与 `src/ir/ops.h` 的 `StrOp` 对齐：join=10、find=12、rfind=13、startswith=14、endswith=15、count=16、upper=0、lower=1、strip 2–7、split 8/9、replace=11、capitalize=21、title=22、isdigit=23、isalpha=24、isspace=25、isupper=26、islower=27、isalnum=28、removeprefix=29、removesuffix=30、splitlines=31、isascii=34 |
| `list[str]` | `pa_list_new(cap, 1)` + `pa_list_append(l, v, 1)` + `pa_list_get/set` | 空字面量在 `AnnAssign`/已定型赋值下按目标元素类型建表（`list[int]`→kind0、`list[str]`→kind1）；字面量元素类型由首元素定 |
| `bool` 注解 | 无（0/1 于 %rax） | `-> bool` 函数、bool 形参、bool 变量；`and/or` 仅在 bool 上下文经 `gen_bool_value` 物化成 0/1 |
| `for x in list[str]`、`len/slice` | 沿用 `pa_list_get` / `(%rax)` / `pa_list_slice` | |

**fail-closed 边界（本轮有意不做）**：`and/or` 的值语义（`x = a or b` 返回操作数本身）不做——
只在 bool 上下文支持，普通值位置一律 rc=2；`bytes`/`b` 模式、`dict`、类、异常、f-string、
生成器、`read(size)`/`write()` 返回值均继续拒绝。

## 2. e2e 口径与结果（`tools/selfhost_io_e2e.sh`）

用例 `tests/selfhost/io_cases/*.py`（10 个）：argv_echo / read_lines / readline_loop / write_echo /
append_mode / ord_chr / str_methods / token_count / missing_file / stderr_note。
每个用例可带同名 `.args`（每行一个实参），harness 在临时目录里对 CPython 与 pa 产物传同样实参；
用例自己创建输入文件（不依赖仓库内数据）。跑法：

```bash
bash tools/selfhost_io_e2e.sh /src/luo-proj/pyadamas/build/lead/pyadamas   # 墙钟 ~24s（含 stage0 构建编译器）
```

实测（2026-12-11，48 核 Linux x86-64，stage0 同 §0；同机有并行负载，耗时是指示值）：

| 用例 | e2e | auto | canonical | 负例 | stage0 | cc_ms | run_ms |
|---|---|---|---|---|---|---|---|
| append_mode | OK | OK | OK(fail-closed) | — | OK | 92 | 0 |
| argv_echo | OK | OK | OK | — | OK | 96 | 0 |
| missing_file | OK | OK | OK | — | OK | 97 | 0 |
| ord_chr | OK | OK | OK | — | OK | 97 | 0 |
| read_lines | OK | OK | OK | — | OK | 98 | 0 |
| readline_loop | OK | OK | OK | — | OK | 99 | 0 |
| stderr_note | OK | OK | OK | — | OK | 100 | 0 |
| str_methods | OK | OK | OK | — | OK | 99 | 0 |
| token_count | OK | OK | OK | — | OK | 103 | 0 |
| write_echo | OK | OK | OK | — | OK | 93 | 0 |
| **合计** | **10/10** | **10/10** | **10/10** | **3/3** | **10/10** | ~97 | 0 |

* `missing_file` 是异常路径用例：open 不存在的文件 → stdout 前缀与 CPython 一致、rc=1 一致；
  stderr 文本不同（pa runtime 单行 `pyadamas: uncaught FileNotFoundError: ...` vs CPython traceback），
  harness 按既有口径只比 stdout+rc。
* 每个用例额外校验：两次发射 `.s` 逐字节相同；`--mode=auto` 产物与 native `.s` 逐字节相同；
  `--mode=canonical` rc=2 且不产出 `.s`/`.s.ir`；stage0 `build -O0` 运行行为等于 CPython。
* 负例 `tests/selfhost/io_neg_cases/`（3 个）：`write_value.py`（`n = f.write(...)`）、
  `read_size.py`（`f.read(3)`）、`binary_mode.py`（`open(..., "rb")`）——全部 rc=2 零产物。

## 3. 既有回归

| 口径 | 命令 | 结果 |
|---|---|---|
| 自举 e2e（native，36 例） | `bash tools/selfhost_e2e.sh <stage0>` | **36/36**（无回归） |
| 自举负例 | 同上 | **25/25**（`list_str`→`list[float]`、`str_compare`→链式比较、`str_index`→`str.index` 三个负例随能力扩展换成仍不支持的构造，总数保持 25） |
| canonical IR+asm 逐字节 | `bash tools/selfhost_asm_diff.sh <stage0> --canonical` | **73/73** IR+asm 逐字节、运行等价 73/73，合计 **53800 行 asm** |
| 8 个 selfhost 模块探针 | `pa_compiler <module>` | 8/8 **rc=2、0 字节产物**（见 §5 首 blocker 表） |

## 4. 本轮修掉的 bug（native 后端）

**slice 临时槽结算错误**（自举后端 bug，会影响任意切片后的代码）：
`gen_slice` 为缺省 bound 只登记了「无 temp」标记，但收尾时按 3 个 bound 全量 `temp_close` →
`ctx.cur` 变负 → 后续 `temp_open` 返回**已占用的局部槽号**（与用户局部变量重叠），
甚至发出非法的 `-0(%rbp)` 操作数。现象：`s[a:b]` 之后紧跟的 `s[c:d]` 读到错误槽、
运行时 `IndexError: string index out of range`（R33 的 token_count 用例暴露）。
修：只对实际分配过 temp 的 bound 做 `temp_close`。修复后切片族 e2e 逐字节一致。

## 5. 「编译 selfhost/lexer.py 还差什么」量化清单

口径：CPython `ast` 静态普查（`tools/selfhost_gap_census.py selfhost/lexer.py`；7745 个 AST 节点、
41 函数、1 类 33 方法），与 R33 后的 native 子集对表。**只列缺口，不参与判定**。

**实际探针**：`/tmp/io_pc selfhost/lexer.py /tmp/x.s` → rc=2、0 字节产物，首拒绝
`statement kind CLASSDEF (ClassDef(Lexer))`。注意这比 R31 的 `statement leaf Import sys` 前进了一大步：
顶层 8 个自由函数（utf8_len/utf8_char/zeros/find_char/parse_signed_int/fmt_float_value/read_source/main）
的签名/注解/体在本轮后**已全部在子集内**，第一墙变成类。

| 缺口 | 处数（lexer.py） | 说明 / 下一步 |
|---|---|---|
| **类 + self 数据面** | ClassDef 1（Lexer，33 方法）；`self.attr` 425（load 362 / store 63，其中下标 99）；`self.method()` 181 次（31 个方法） | **第一墙**。需要：类定义/字段布局/`__init__`/方法调用/`self` 作为隐式形参/字段读写与下标。这一项是 stage2 的最大单体工作量 |
| **u64 注解 + 无符号语义** | `u64` 注解 8、`cast_u64(...)` 调用 6（+ 十进制大整数常量） | 都在 class 方法内（mag/base64 的模 2^64 运算）；native 的 `>> << & |` 已有，但 u64 的**环绕/无符号比较**需单独建模，未做 → 保持 fail-closed |
| **bytes 面** | `bytes([...])` 3、`.decode(...)` 3 | `utf8_char` 用 `bytes(...).decode("utf-8","surrogateescape")` 保留 WTF-8；native 无 bytes 类型 |
| **异常** | `Raise` 22、`Try` 1 | fail-closed 报错路径；需要异常对象/抛出/传播（native 目前只依赖 runtime 未捕获异常退出） |
| **f-string** | JoinedStr 8（FormattedValue 7） | 都在 debug/dump 辅助函数；需要 f-string 解析 + 拼接发射 |
| **dict** | Dict 4（`dict[str,str]` 注解 4） | `self.kw` 关键字表；需要 dict 类型 + 下标/方法 |
| **Tuple** | 4 | 多值/解包（`self.pos, self.line = ...` 形态）；需要多返回值或元组 |
| **BoolOp 值语义** | BoolOp 76 | bool 上下文（条件/返回 bool/bool 形参/bool 变量赋值）**已支持**；非 bool 值语义（`x = a or b` 返回值本身）仍 fail-closed，静态无法细分，编译时会逐处撞 |
| ~~import sys~~ | 1 | ✅ R33 已支持 |
| ~~open/read/write/close~~ | 1/1/1/1 | ✅ R33 已支持（文本模式、语句形式 write） |
| ~~str 方法/下标/切片~~ | join 7、lower 1、append 52、Subscript 147、Slice 20 | ✅ R33 覆盖（`.decode` 除外，见 bytes） |

**结论**：lexer.py 的剩余缺口从「I/O + import」变成了**类（最大）+ u64/bytes/异常/f-string/dict**；
这 5 项都不是「改一改」级，建议下一轮单独立项「native 类/self 数据面」（它同时是 parser/lower/asm
各模块的共同第一墙：其余 7 个 selfhost 模块的首 blocker 分别是 `ArgRec/Node/EmitState/Ty` 注解与
`from-import`，见 §6 表）。**本轮不碰这些，保持 8/8 fail-closed。**

## 6. canonical 路径：本轮保持 fail-closed（负结论 + 量化）

canonical 契约是「与 stage0 `asm -O0` **逐字节**」，扩一处构造就要连 RC mark/temp/cleanup 精确序列
与槽号一起复刻；R32 的 73/73 是 int/str/list 子集上的成果。本轮**没有**扩 canonical：

* 10 个 io 用例 canonical 全部 rc=2、零产物（harness 每例断言）；第一拒绝原因：
  `statement leaf Import sys` 9/10、`list element type str` 1/10。
* 预算量化：一个代表用例 `readline_loop.py` 的 stage0 `ir -O0` 是 **384 行 IR**，涉及 25 种
  `call.rt`（pa_file_open/readline/write/close、pa_sys_argv、pa_str_method、pa_chr、pa_str_slice、
  list.new/append、外加 rc_mark/temp/cleanup/inc/dec/print 序列）与 `file`/`list[str]` 新槽类型。
  即 canonical 扩窗 = lower.py 的 file/argv/str-method 数据面 + asm.py 的对应槽/调用发射，
  按 R32 一整个并行子代理的量级估计，不适合塞进本轮 60–90 分钟窗口。
* **auto 回退可用**：`--mode=auto` 先试 canonical、失败回退 native；10/10 产物与 native 逐字节相同，
  所以 stage1 编译器用 auto 可以编译「pa 写的小工具」而不是拒绝。

## 7. 未验证 / 风险

* **RC/GC 未建模**（R29 既有口径）：native 不生成 inc/dec，I/O 对象的 `str/list[str]/file` 只分配不释放；
  短命 e2e 语义不受影响，但**长跑/大量文件 I/O 会持续涨内存**（stage2 前必须补栈槽所有权）。
  `close()` 会释放 C `FILE*`，但 file 对象本身仍 leak。
* **异常只验证了外部行为**：open 失败的 stdout 前缀 + rc=1 与 CPython 一致；stderr 文本不同，
  且未验证「捕获后继续执行」（try/except 不在子集）。
* **write() 返回值与 read(size) 的码点/字节口径差异**已 fail-closed（3 个负例固化）。
* **argv[0]** 是二进制路径（stage0/pa 口径，与 CPython 脚本路径不同）；用例不打印 argv[0]。
* **未跑 ASan/difftest**：本轮零 `runtime/`、零 C++/codegen 改动（只改 pa 写的 native 后端 + 测试脚本），
  按 AGENTS §3/§4 不需要；`runtime/` 的 file/ord/chr 接口是既有 C 代码，未触碰。
* **同机负载**：io harness 的 cc/run 耗时是指示值；逐字节/rc 判定不受影响。

## 8. 复现

```bash
# 1) I/O 子集 e2e（10 正例 + 3 负例 + auto 回退 + canonical fail-closed + stage0 交叉校验）
bash tools/selfhost_io_e2e.sh /src/luo-proj/pyadamas/build/lead/pyadamas

# 2) 既有自举回归（36 正例 + 25 负例）
SELFHOST_E2E_RT_O=/src/luo-proj/pyadamas/build/lead/rt.o \
  bash tools/selfhost_e2e.sh /src/luo-proj/pyadamas/build/lead/pyadamas

# 3) canonical 73/73 逐字节回归
bash tools/selfhost_asm_diff.sh /src/luo-proj/pyadamas/build/lead/pyadamas --canonical

# 4) lexer.py 缺口 census
python3 tools/selfhost_gap_census.py selfhost/lexer.py
```
