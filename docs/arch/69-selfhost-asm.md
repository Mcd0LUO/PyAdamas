# 69 — 后端自举起点：pa 写的 asm 发射器与确定性契约（R28）

> 状态：2026-12-11，R28（asmproto），基线 `a3d4ea2e`，worktree `p36-asmproto`。
> 本文所有数字都在本分支实跑得到；复现命令见 §6。

## 1. 目标与结论

后端自举（P2）的第一个可验证切片：**用 pa 写一个 x86-64 asm 发射器**，输入是
stage0 `pyadamas ir -O0` 的文本 IR dump，输出与 stage0 `pyadamas asm -O0` 对同一
源文件产出的 GNU as 汇编**逐字节一致**。这回答两个问题：

1. pa 能不能表达后端发射器需要的数据结构/控制流（结论：能，见 §5 的代价）；
2. asm 输出里哪些部分是**可依赖的确定性契约**、哪些随路径/版本漂移（§3，这是
   后续 fixed-point 验收的前提）。

**结果**：`selfhost/asm.py`（1046 行 pa）+ `tools/selfhost_asm_diff.sh` 对
`tests/selfhost/asm_cases/` 的 **9/9 个用例逐字节一致**（合计 4174 行 asm），
并由 GNU `as --64` 独立汇编通过；同一 IR 重复发射字节相同。

## 2. 管线

```
src.py ──stage0 `ir -O0`──> IR 文本 ──selfhost/asm.py(pa, stage0 编译)──> out.s
src.py ──stage0 `asm -O0`──────────────────────────────────────────────> ref.s
diff out.s ref.s == 0  ⇔  对拍通过
```

`selfhost/asm.py` 只消费 IR 文本 + 源路径，不调用 stage0、不预生成 asm、不按用例特判：
每个 IR 指令按 opcode 走通用发射模板；数据段/调试表/`main`/shim 由模块结构生成。

## 3. asm 输出确定性契约（P2 可直接依赖的部分）

### 3.1 依赖输入（相同输入 ⇒ 相同输出）

- **IR 文本**：stage0 `ir -O0` 的 dump 是本文发射器的唯一语义输入（指令顺序、vreg 编号、
  基本块划分、字符串 pub/类型注解都来自它）。
- **源路径**：必须传 stage0 解析后的**绝对路径**（`realpath`）。stage0 会把命令行给的路径
  规范成绝对路径并写进 asm；相对/绝对路径会得到不同 asm。
- **stage0 版本**：label 编号顺序、RC 内联形态、帧布局都是当前后端实现属性（见 3.2），
  换 stage0 版本必须重新对拍。

### 3.2 可依赖的确定性构造（本文已实现并验证）

| 部分 | 契约 |
|---|---|
| 字符串对象 `.LstrN` | pub=码点数、size=UTF-8 字节数；hash = FNV-1a（offset basis `1469598103934665603`、prime `1099511628211`）+ mix64（`^>>30, *0xbf58476d1ce4e5b9, ^>>27, *0x94d049bb133111eb, ^>>31`），长度 >7 写 hash 否则 `.quad 0`；`+0/+8/+16/+24/+32` 五字布局固定 |
| 模块符号 | entry 模块恒为 `pyadamas$_1_1entry_1_1$v$0`（module=`__entry__`, version=`0` 的单射编码），全局槽 = `<mod>$g$<name>`、根表 = `<mod>$roots` |
| 函数符号 | `pyadamas_fn_{fi}{irname}`；`.Lf{fi}` / `.Lf{fi}_b{bi}` / `.LdbgStart{fi}` / `.LdbgEnd{fi}` / `.Lshim{fi}` / `.Lshimfastf64{fi}` 编号固定 |
| 帧布局 | `out_bytes = round16(max(16, max_call 8*(args+2)))`；`pad = out_bytes + locals`，`locals` 按 `(out+8*total_slots+15)` 对齐到 CFA≡8 (mod 16) |
| 槽分配 | vreg 精确 live interval（块内后向扫）+ 线性扫描（按 start/end/vreg 排序，`(end,slot)` 最小堆 + LIFO 空闲表）；无定义无使用的死 vreg 统一进末尾哨兵槽 |
| RC 内联 | str/bytes 走「先查永生哨兵」形态；其余走 `sub → jle decle1 → jo` 形态。`fresh_label` 每函数从 0 计数，dec 固定先分配 `decle1` 再 `decslow/decdone`，inc 先 `nonpos/slow/done` |
| 数据段顺序 | strings → `.Lstrtab` → `.bss` 全局 → roots → 每函数 `.LclosN` → `.rodata`(dbfile/fnname) → `.text/.file` → 函数体 → shims → `.Ldbgtab` → `main` → `.note.GNU-stack` |
| 调试表 | 每函数 start/end 各 4 字；每条 `.LdbgN` 记录（label, fnname, line, col=0）4 字；`.quad` 计数 = `2*nfunc + n_line_records`。`.LdbgN` 编号按发射顺序全局递增 |
| 重复运行 | 同一 stage0 版本 + 同一绝对路径，多次 `asm` / 多次 pa 发射**逐字节相同**（harness 内 cmp 校验） |

### 3.3 明确**不**可依赖（路径/环境/版本相关）

- `.Ldbfile`、`.file 1`、`__file__` 字符串（`string #1`）内嵌**绝对源路径**；换目录/挂载点
  即变化。fixed-point 比较必须在固定路径下做，或按 §4 归一化。
- 输出不含时间戳/随机数/PID（已验证重复运行一致），但**不含** `-O` 档位不变性：
  当前只对 `-O0` 定义；`-O1/-O2` 会引入向量化/融合，不在本契约内。
- `PYADAMAS_*` 调试环境变量不影响 asm 正文（本文观察），但 `PYADAMAS_NO_RA` 等
  开关会改变 codegen；默认环境是契约前提。
- Windows/Win64 目标（`%fs` TLS、`pa_dyn_ret_f64`、CFI 都不同）不在本文范围。

## 4. 与 fixed-point 验收（self-hosting §6）的关系

直接比二进制要求 asm/链接全确定。本文给出可操作的归一化集合：
(a) 固定编译目录（路径稳定）；(b) 比 `.s` 文本而不是可执行文件；(c) 若必须跨路径比较，
仅替换 `.Ldbfile`/`.file`/`__file__` 三处路径串即可（其余 3.2 部分不随路径变）。

## 5. 支持子集与未覆盖（下一步入口）

**已支持**（逐字节验证）：空模块；`def f() -> int: return <常量/整数表达式>` 的
单基本块、无参数、无局部变量函数；多函数模块；整数 `+ - *`、单目负号；模块入口的
字符串/全局/`func.addr` 初始化、`pa_rc_inc/dec` 内联、`pa_vt/gc/rc_shutdown`、返回。

**未覆盖（按对拍价值排序）**：
1. 命名槽（参数/局部变量）→ 触发 `assign_slot_regs` 提升（callee-saved 寄存器）与
   帧记录（owned/scan），是下一个缺口；
2. 多基本块（`if/while`）→ 需要 CFG 活跃性（I 已按 CFG 语义实现块级 live_in/out，
   但当前拒绝 >1 块）；
3. `print`/容器等运行时调用（当前只白名单 3 个 shutdown + rc inc/dec；其余报错）；
4. unknown 类型/tag 区、类/异常/生成器、`-O1/-O2`；
5. 调试行表：IR 文本 dump **不含**源行映射，本文从源文件「顶格 `def` 行」推导，
   因此用例限定「每个函数单行、无其它顶层语句」。真实前端要传 `line_table`。

**pa 侧踩坑记录**（给后续自举源码风格参考）：
- dataclass 字段不支持 `list[其它dataclass]`（v1 只允许标量容器）→ 改用普通类 +
  `self.x: list[T]` 注解（普通类、函数参数/返回值的 `list[T]` 都可以）；
- 64 位 hash 需要无符号语义：pa `int` 是 i64，逻辑右移用 `(h>>k) & ((1<<(64-k))-1)`，
  64×64 乘法用 16 位分肢手写 `mul64`（避免有符号溢出/UB），常量 `0xbf58…` 以
  负数字面量表示；
- 大字符串拼接/列表 join 性能足够（本文 1046 行程序 stage0 `build -O1` 约 0.01 s，
  逐用例发射 ~4 ms，含进程启动）。

## 6. 复现

```bash
# 在 worktree 根目录；STAGE0 指向 stage0 编译器（主线 build/lead/pyadamas）
STAGE0=/src/luo-proj/pyadamas/build/lead/pyadamas

# 一键对拍（构建 pa 发射器 → 9 用例 ir→asm 对拍 → as 语法校验 → 重复发射一致性）
bash tools/selfhost_asm_diff.sh "$STAGE0"
# 期望输出末行：selfhost asm diff: pass=9 fail=0 skip=0

# 单用例手跑
src=$(realpath tests/selfhost/asm_cases/c2_arith_mix.py)
$STAGE0 ir  -O0 "$src" > /tmp/x.ir
$STAGE0 asm -O0 "$src" > /tmp/x.ref
$STAGE0 build -O1 -o /tmp/pa_asm selfhost/asm.py
/tmp/pa_asm /tmp/x.ir "$src" > /tmp/x.mine
diff /tmp/x.mine /tmp/x.ref && echo BYTE-IDENTICAL
```

### 6.1 本轮实测（`build/lead/pyadamas`，Release）

| 用例 | asm 行数 | 结果 |
|---|---|---|
| c0_empty / c1_ret_const / c2_arith_mix / c3_arith_paren | 289 / 428 / 436 / 436 | 逐字节一致 |
| c4_arith_sub / c5_two_funcs / c6_mul_chain / c7_ret_neg | 432 / 571 / 436 / 432 | 逐字节一致 |
| c8_three_funcs | 714 | 逐字节一致 |

- 对拍：**9/9 通过，0 差异**，合计 4174 行 asm；`as --64` 全部通过；重复发射 md5 相同。
- 发射器规模：`selfhost/asm.py` 1046 行 pa（含注释/空行），对应用例源码 9 个共 12 行。
- 时间（本机，仅记录口径）：stage0 `asm -O0` 全流程 ~5.8 ms/用例；pa 发射器吃 IR 文本
  ~4.3 ms/用例（含进程启动）。两者不可比（前者含前端/类型检查/降级）。
 - 运行等价：pa 发射的 `.s` 与 stage0 `asm` 输出逐字节相同，因此 stage0 `build -O0` 的
  可执行文件行为即等价；9/9 用例 stage0 构建的二进制 stdout 与 CPython 3.14 逐字节一致
   （本子集程序只有函数定义、无顶层输出，同时比对退出码；未单独链接 pa 发出的 `.o`：
   链接需要 runtime 目标文件，而逐字节相同的 asm 已覆盖语义等价，`as` 校验覆盖语法/重定位）。

## 7. 风险

1. 本文发射器**复刻的是 stage0 当前后端的字节形态**：stage0 任一 codegen 改动（label 顺序、
   RC 内联、帧布局）都会破坏对拍——这是自举的固有契约，需要把本 harness 进 CI 闸门。
2. IR 文本 dump 是 stage0 的调试输出，不是稳定 ABI；P2 应改为直接消费 pa 侧的 IR 结构
   （或冻结 dump 格式）。
3. 支持子集窄：命名槽/多块/print 未做，因此「自举后端」尚不成立，只是可对拍的起点。
4. 未改 C++ 主树、未改 runtime；无新开关（纯新增文件），不影响既有 asm。
