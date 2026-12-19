# 74 — R30 自举：canonical 全链 29/29 逐字节、ast 731/731、typecheck 98.6%、e2e 36/36；str_build 1.23（2026-12-11）

> 本轮自举关键突破：**pa 编译器（AST→lower→IR→asm）在 int 子集上与 stage0 `asm -O0` 逐字节一致（29/29，IR 2351 行 + asm 15970 行双逐字节）**；前端 ast 对拍 **731/731 = 100%**（dataclass 展开补齐）；typecheck 一致率 **98.6%**（正例零误报）；e2e **36/36 + 负例 25/25**；str_build **Ir −17.5%、pin 1.23**；网络 M>1 spin 锁（stream M4 1.28×）。

## 0. 闸门

- full：suite **805/0**、difftest **735/0**、cache_key、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size 全绿。
- **全量 ASan 805/0**（runtime 改动：str builder + net spin 锁）。
- **net 门禁 PASS**（A/B + M≥4 缩放 + stability 120/120）。

## 1. 自举前端：ast 对拍 100%（`desugar.py` + dataclass 展开）

- typecheck 期 dataclass 展开移植（`__init__`/`__repr__`/`__eq__`、field(default)/default_factory 改写、继承/qualname/用户方法不覆盖）对齐 `src/typecheck/dataclass.cpp`。
- 实测：`tools/selfhost_ast_diff.sh` **731/731 = 100.0% 逐字节**，mismatch=0、desugar-gap=0、**typecheck-gap=0**（R29 剩 5 个 dataclass 全清）。

## 2. 类型检查：一致率 93.4% → 98.6%（`typecheck.py` +1680 行）

- 新增：类/字段/方法/继承/attr 查找、None 窄化（is/is not/真值/assert/elif/早退/while/赋值合并）、`except E as e`、`Generator.send`、`__len__/str/repr/eq/bool` 契约、struct（字段/构造 arity/--）、cimport `.cpya`（struct/不透明句柄/ptr[T]/buffer/回调）、stdlib 模型（deque/struct_time）、大整数字面量四类上下文、big 移位、固定星号 arity。
- 实测：**857/869 = 98.6%**（基线 93.4%）、正例 **752/752** 零误报、首条错误行对齐 **101/105 = 96.2%**。剩 12 个 false-neg：StringIO 模型 1、match 模式 3（需 parser 记录 pattern）、单态推断 8（float-slot/hole/未标注形参）。

## 3. 后端 canonical：pa 编译器输出与 stage0 逐字节（`lower.py` 1670 行 + `asm.py`）

- `selfhost/lower.py`：AST → stage0 `-O0` IR 文本。复刻 vreg 空洞（rc_mark/loop_mark/fn_mark）、`__pa_main` 固定序列、if/while/for-range、call.direct、行号；**关键契约**：局部槽号 = typecheck `Scope::vars`（`unordered_map`）迭代顺序 → 复刻 libstdc++ `std::hash<std::string>`（murmur64A）+ prime 桶增长 + 链/桶前驱迭代语义（按声明顺序会错 2~9 个槽号）。
- `pa_compiler.py` 新增 `--mode=canonical|auto`（默认 native 保住 R29 宽子集）；`tools/selfhost_asm_diff.sh --canonical` 全链模式（IR 逐字节 + asm 逐字节 + as + 确定性 + 运行等价）。
- 实测：**29/29 IR 与 asm 双逐字节**（2351 行 IR / 15970 行 asm，0 diff）；R29 IR→asm 模式 29/29 不变；canonical 3998µs/例（含进程启动）。
- 边界：elif/表达式行号（pa parser 只记语句行）、`// %` IR 形态（需 asm3 除法序列）、容器/类/浮点 fail-closed exit 2。

## 4. pa_compiler 子集扩展：e2e 36/36 + 负例 25/25

- native 后端新增 for range（1~3 参/正负步长）、`for x in list[int]`、list 字面量/append/len/下标/`+=`、float（字面量/四则/比较 NaN/条件/参数返回/int()/float()/str()）、str 字面量/+/+=/len/str(int)、多参 print、bool 打印。
- 源码 token 顺序对齐修 float 常量 dump 精度（`%.6g` 退化）；e2e 链接 stage0 `rt.o`。
- 实测：**e2e 36/36**（stdout 逐字节、确定性、stage0 交叉校验）、负例 **25/25** fail-closed；编译 1.78ms/例（parse 1285µs/lower 353µs/emit 146µs，cc 99ms）。真语料 tests/run 736 文件：4 accepted（输出全等 CPython）、732 exit 2、0 崩溃/超时。

## 5. 性能：str_build builder 形态融合（Ir −17.5%，pin 1.43→1.23）

- `PYADAMAS_STR_BUILDER`（默认 -O2 开，=0 逐字节回退）：`parts=[]; for: parts.append(x); "".join(parts)` 形状 inextricably 融合为字节缓冲 builder（`MakeList.imm 1→0`、append→`pa_sb_append`、join→`StrOp::SbFinish`）；runtime 侧 `pa_sb_append`/`pa_sb_finish`（容量按字节、元素即时释放、一次 str 分配+一次拷贝）；inline_containers 快路径单字节直写。
- 实测：str_build Ir **458.16M → 377.89M（−17.52%）**、`pa_str_method` 95.96M→4.36M、list 生命周期趟消失；pin **62.22→53.18ms（−14.5%）**、**pa/Go 1.43→1.23**；fasta Ir −0.71%（墙钟持平）；其余 16 个 -O2 产物逐字节不变。

## 6. 网络：M>1 per-fd 读缓冲自旋锁（`PYADAMAS_NET_RBSPIN` 默认开，=0 回退）

- M>1 的 per-fd 读缓冲锁 pthread_mutex（每次 recv 一对 40–60ns）→ 原子 exchange + pause 自旋 64 次 + sched_yield；临界区无 vthread 让出点，语义等价；M=1 零锁逐位不变。
- 实测（gate.py --runs 9，8% 阈值）：M=1 全格 0.995–1.008；stream-8B **M=4 1.279×、M=8 1.102×**；pp-8p M=8 1.048×、pp-32p M=4 1.022×；UDP 0.99–1.01；M≥4 缩放判据全过；stability 120/120。
- 负结论：常驻自旋 pp M4 0.95×、发送缓冲 256→64KB（4KB +28% CPU）、去锁上界（+8~14%）等未做；单流 stream M>1 仍 <1（跨核唤醒主导）；C 对照 pp-8p M8 28.5ms vs 41.1ms，剩余 ~40% 在 syscall 数。

## 7. 下一步

1. **asm3**：`// %` 除法 IR 形态 + 帧记录/容器/字符串，canonical 覆盖 tests/run 更多程序；e2e 的 10 例超子集（// % += not str print）进 canonical。
2. typecheck 剩余 12 个 false-neg：match pattern（parser 记录）、单态推断（float-slot/hole/未标注形参）、StringIO。
3. `selfhost/bootstrap_fixedpoint.sh` 雏形：stage0 编译 pa 编译器 → 用 pa 编译器再编译自身源码（int 子集）验证 stage1/stage2 行为一致。
4. 12 基准/realistic 继续（str_build 1.23 后看 queue_sim/其余）。
