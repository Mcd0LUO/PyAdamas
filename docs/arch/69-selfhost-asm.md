# 69 — 后端自举起点：pa 写的 asm 发射器与确定性契约（R28）

> 状态：2026-12-11，R29（asm2，本文 §5/§8 为新增），基线 `8cdd999d`，worktree `p37-asm2`。
> R28 的结论保留在 §1–§7；R29 把后端自举从「单块纯算术」推进到
> 「命名槽 + 多基本块 + 直接调用 + print(int)」，并新增 IR 行号 dump 契约。
> 本文所有数字都在本分支实跑得到；复现命令见 §6 与 §8.6。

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

**R28 已支持**（逐字节验证）：空模块；`def f() -> int: return <常量/整数表达式>` 的
单基本块、无参数、无局部变量函数；多函数模块；整数 `+ - *`、单目负号；模块入口的
字符串/全局/`func.addr` 初始化、`pa_rc_inc/dec` 内联、`pa_vt/gc/rc_shutdown`、返回。

**R29 新增支持**（同样逐字节验证，见 §8）：
1. **命名槽**：int/bool 参数与局部变量，按 stage0 `-O0` +`PYADAMAS_NO_RA=1` 的
   「读写次数降序、槽号升序取前 N」规则提升到 callee-saved（`%rbx/%r12/%r13/
   `%r14/%r15/%rbp`），含帧布局（`out_bytes + 8*(n_named+n_vreg_slots)`）、序言
   清零/形参落位/递归栈守卫、尾声 CFI 与多条 return 路径；
2. **多基本块**：`jump`/`branch`（含 `cmp`+`branch` 融合、直接对 bool 值分支）、
   块标签 `.LfN_bM`、回边目标 `.p2align 5` 循环头对齐（含 `PYADAMAS_ALIGN_COND`
   过滤）、逐指令源行 `.loc`/`.LdbgN` 调试表；
3. **调用**：`call.direct`（int 实参按 SysV 装寄存器、`xorl %eax,%eax`、返回值落
   目标槽/融合槽）、`print(int)` 运行时序列（`pa_print_lock/sep/end/unlock/
   `pa_print_i64`）；
4. **IR 行号契约**：stage0 `ir -O0` dump 现在每条指令带 ` ; <ty> @<line>`
   （`src/ir/ir.cpp` `dump_ir`；无行号时输出与旧格式相同），发射器据此重建调试表；
5. 生产者→`store.slot` 融合（仅当目标槽已提升到寄存器）、可延迟常量、
   `load.slot` 单次使用别名（仅提升槽）等 `-O0` 发射规则。

**仍未覆盖（按对拍价值排序）**：
1. **默认环境的 `assign_slot_regs` 线性扫描**（本文固定在 `PYADAMAS_NO_RA=1` 口径，
   §8.2）；这是「默认环境逐字节」的最后一个命名槽缺口；
2. 帧记录（owned/scan 槽、堆引用槽）、str/容器/类/异常/生成器、unknown/tag 区；
3. 浮点、`/ // % **`（不同指令序列）、高层运行时调用（除 print/RC/shutdown 外）；
4. `-O1/-O2`（块布局重排、branch 反转等，属另一套发射契约）。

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

## 8. R29：命名槽 + 多基本块 + 调用（asm2）

### 8.1 目标与结果

把 `selfhost/asm.py`（1046 → 1824 行 pa）从「单块、无命名槽、纯整数」扩到
「命名槽 + 多基本块 + 直接调用 + print(int)」，用例从 9 个扩到 **29 个**
（9 个 R28 旧例 + 20 个新例，全部在 `tests/selfhost/asm_cases/`）。

| 口径 | 结果 |
|---|---|
| asm 逐字节对拍 | **29/29 通过**，合计 **15970 行 asm**，0 diff |
| GNU `as --64` 语法校验 | 29/29 通过 |
| 重复发射确定性（cmp） | 29/29 相同 |
| 运行等价（`build -O0` 二进制 stdout vs CPython 3.14） | **29/29 一致** |
| 新例覆盖 | 参数/局部变量、if/else、while、嵌套 while、for-range、递归
  （fact/fib）、多 return、4 参数调用、调用链、模块全局、bool 短路、
  寄存器槽溢出（10 局部变量）、未调用 print 的多值输出 |

### 8.2 子集契约：固定「简化开关」

发射器建模的是 stage0 在下列环境变量下的 `-O0` 发射路径；`tools/selfhost_asm_diff.sh`
在**同一次进程环境**里导出这些变量并据此生成参考 asm（ref）与运行二进制：

```
PYADAMAS_NO_RA=1          # 命名槽按读写次数提升（替代默认线性扫描）
PYADAMAS_FWD_TEMP=0       # 关「取值结果留 %rax / 免落临时槽」融合
PYADAMAS_SLOT_FWD=0       # 关 store.slot -> load.slot 的 %rax 转发
PYADAMAS_FWD_GLOBAL=0     # 关单次 load.global 直用
PYADAMAS_CALL_LEA=0       # 关实参直入寄存器（lea）
PYADAMAS_INT_TESTFUSE=0   # 关 x&M 零值判定融合
PYADAMAS_STG_FWD=0        # 关 store.global 转发
PYADAMAS_LEN_CMP=0        # 关 len 直比较
PYADAMAS_IDX_FAST=0       # 关 unchecked 下标装载融合（本子集用不到）
PYADAMAS_RA_SLOTALIAS=0   # 关只读槽 load 别名
```

**为什么固定**：默认 `-O0` 仍启用 `assign_slot_regs_linear`（块级活跃性 + 线性扫描）
和多项 peephole 融合；逐条复刻它们的代价远高于本轮目标。固定的这组开关**只影响
命名槽寄存器分配与发射期融合**，不改变 IR/语义；ref 与 pa 消费同一份 IR。
这是**显式的、可回退的子集边界**，不是按用例特判：脚本里没有任何用例名/形状分支。

### 8.3 stage0 变更（契约变更，需重建 stage0）

`src/ir/ir.cpp` 的 `dump_ir` 现在在每条指令后追加 ` ; <ty> @<line>`（无行号时
与旧格式逐字节相同；这是**调试 dump** 的加法，不影响 codegen）。理由：调试表
需要每条指令的源行，旧 dump 没有；R28 只能从「顶格 def 行」推导，无法覆盖多行
函数体。**旧 stage0 的 IR dump 不兼容本发射器**：`tools/selfhost_asm_diff.sh` 会
先探测 ` ; @` 注解，缺失时以 exit 2 报错并提示重建 stage0。

本轮为验证在**私有构建目录** `build/asm2` 构建了 stage0（未触碰 `build/lead`，
未改 runtime/后端/前端代码）。合入后 lead 需重建 `build/lead` 再跑本 harness。

### 8.4 实现要点（与 stage0 `-O0` 发射顺序对齐）

* **vreg 栈槽**：移植 `assign_vreg_slots`（块级 live_in/out 不动点 → 块内后向精确
  活跃区间 → 按 (start,end) 线性扫描 + `(end,slot)` 最小堆 + LIFO 空闲表；死 vreg
  统一末尾哨兵槽；multi-def 独占全函数）。偏移 = `out_bytes + 8*(n_named+slot)`。
* **命名槽**：score=load/store 次数；int/bool 且 score>0 的槽按 (score 降序, 槽号升序)
  取前 min(6,·) 个 → `%rbx,%r12,%r13,%r14,%r15,%rbp`，序言逐个 push + CFI。
* **帧**：`out_bytes = round16(max(16, max_call 8*(nargs+2)))`；
  `pad = out_bytes + align8((8*n_saved+out_bytes+p)≡8 mod 16)`；序言后 
  `cfa = 8 + 8*n_saved + pad`，尾声逐步回退。
* **发射期状态**：`alias_`（单次使用 load.slot → 槽寄存器）、`const_val_`
  （可延迟 int32 常量 → 立即数操作数）、`dst_loc_`（生产者→store.slot 融合时
  直接写目标槽）、块内 `first_use`/`store` 位置表（load.slot 别名 clobber 判定）。
* **分支**：`cmp`+`branch` 融合成 1 条 `cmpq` + 条件跳 + 无条件跳；直接对 bool 值
  分支 = `cmpq $0` + `jne`/`jmp`；`jump` 恒发（`-O0` 不做布局反转）。
* **调试表**：函数起点/终点 + 每条行变化 `set_loc`；`main`（f0）用 IR 行号，不再
  依赖源文件 def 行推导。

### 8.5 负结论 / 风险

1. **默认环境（不 pin 开关）不逐字节**：默认 `PYADAMAS_NO_RA` 下命名槽由线性扫描
   分配，寄存器编号与「热度」口径不同（`ism` 与 `pad` 不变，只是槽→寄存器映射
   不同）。这是下一轮（asm3）的工作项，不是失败用例被跳过——harness 固定口径后
   全部通过。
2. IR 文本 dump 正式成为自举后端的**输入契约**（行号格式）；再改 dump 必须同步
   更新 `selfhost/asm.py` 的解析与本文。
3. 29 个用例仍只覆盖 int/bool/print(int)；str 槽、容器、类、异常、浮点、`/ // %`
   未覆盖，发射器遇到即 exit 2（不静默）。
4. 固定的 10 个环境变量是**临时边界**；后续应收敛为「默认 -O0 全部逐字节」。
5. **真语料 `tests/run` 自动扫描（735 个 .py，同一 stage0/开关）**：逐字节一致
   **2** 个（`contract_typed_ok.py`、`sizeof_cstruct.py`）、发射器因不支持 op 报错
   **730** 个（容器/字符串/类/异常/浮点等，按设计 exit 2）、**1** 个 diff
   （`427_join_bool_int.py`：三元/短路产生的 `call.direct` 单次使用结果被 stage0
   留在 `%rax` 转发，本发射器多落一次 vreg 槽；属未建模融合，非静默错值）。
   因此本轮用 20 个**新增** int-only 用例（§8.1）承担覆盖，而不是从 `tests/run` 抓取：
   该目录的「简单程序」大多仍含容器/字符串，落在子集外。语料外**不保证逐字节**，
   但遇到不认识的 IR op 一定报错而不是产出错 asm。

### 8.6 复现

```bash
# stage0 需含 R29 的 IR 行号 dump（本分支 src/ir/ir.cpp）
cd /src/luo-proj/.wt/p37-asm2
cmake -S . -B build/asm2 -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build/asm2 -j8 --target pyadamas
# 一键：29 用例 逐字节 + as 校验 + 确定性 + 运行等价
bash tools/selfhost_asm_diff.sh build/asm2/pyadamas
# 期望末行：selfhost asm diff: pass=29 fail=0 runtime_ok=29 runtime_skip=0 total_asm_lines=15970
```
