# 117 — R54 fib 残差：尾递归模加法（TRMA）pass 的实现与判负（2026-12-12）

> **结论：TRMA pass 已实现并全量验证语义等价，但性能判负 —— 不建议默认开。**
> fib 上不论 1 层还是 2–8 层「循环套循环」，Ir / 条件误预测 / 墙钟都劣于现状
> （self_unroll layer2）：pin 口径 L1 **1.80×**、L2 **1.41×**、L8 **1.52×** vs
> 现状 **1.32–1.34×**（同窗口 g++ -O2 = 1.00）。**fib pa/C++ ≤1.2 本轮未达成**，
> 现状比值不变。根因：pa 的**函数调用成本（叶子快路径 + 短序言 ≈ 9.5–16 Ir/节点）
> 低于累加器循环的每轮成本（≈12–14 Ir/节点）**，用循环换调用不划算；C++ 能赢是因为
> SSA/PHI 让循环变量常驻寄存器、且递归内联后只有 314 行代码。另附对照实验
> 「classic 递归内联深度」（静态指标更好、墙钟不改善）进一步说明剩余空间不在调用数。
> 代码保留为 **opt-in（PYADAMAS_TAILR1，默认 0=关）**，默认路径产物与基线**逐字节相同**。

## 0. 汇总数据（fib N=32；-O2；cachegrind --branch-sim；pin 15–21 轮同窗口）

| 变体 | Ir | 条件分支 | 条件误预测 | 动态调用数 | fib asm 行 | pin pa/C++ |
|---|---|---|---|---|---|---|
| **现状**（self_unroll layer2，默认） | 70,662,456 | 7,969,424 | 710,844 | 1,718,016 | 896 | **1.32–1.34** |
| TRMA L1（仅累加器循环） | 98,943,243 | 10,616,998 | 1,228,877 | 3,524,561 | 512 | 1.80 |
| TRMA L2（循环套循环 1 层） | 87,416,148 | 8,438,701 | 929,756 | 1,346,148 | 584 | 1.41 |
| TRMA L3 | 88,652,232 | 7,766,890 | 1,125,611 | — | 651 | — |
| TRMA L4 | 80,011,873 | 8,438,701※ | 1,060,075 | — | 718 | — |
| TRMA L8（最深） | 75,130,820 | 7,766,890※ | 693,896 | 75,582 | 962 | 1.52 |
| g++ 15.2 -O2（分母） | 56,414,402 | 5,540,587 | 547,413 | ~303,000 | 314 | 1.00 |

※ 分支数按 cachegrind 输出；pin 窗口 loadavg 6.3–9.1（并行子代理），L1/L2/L8 与
L0 的**相对**结论同时被 Ir/误预测/调用数三组独立数据交叉印证，不依赖单窗口绝对值。

作用面（12 基准 + 6 realistic，逐文件 asm md5 与基线对照）：**只有 `fib.py` 变化**
（`tailr1] fib_1`），其余 17 个文件逐字节相同 → 本 pass 无跨基准回退风险。

## 1. 探针：g++ tailr1 的语义等价形态（stage0 asm）

- `g++ -O2 -S bench/compare/fib.cpp`：函数体是「**一个循环 + 每轮一次 `call fib`**」；
  `-fdump-tree-all` 的 `048t.tailr1` 给出 GIMPLE：`n`/`add_acc` 双 PHI 循环，
  注释 `Eliminated tail recursion in bb 4 : _12 = fib (_3);`。
- 数学形态：`f(n) = A(n) + f(n-k)`（A 含另一个自调用）⇒
  `f(n) = A(n) + A(n-k) + … + A(n-mk) + base(n-mk-k…)`。
  int64 加法回绕下加法满足结合/交换律（docs/language.md「整数宽度、溢出与位运算」：
  溢出回绕），所以重排成左结合累加结果**逐位相同**；基例只在检查为真时取。
  该形状不依赖函数名/基准名，常数系数、单参数、k≥1 均可。
- 这也解释了为什么 `-fno-optimize-sibling-calls` 能关掉该形态（R52 已记录）。

## 2. 实现（`src/opt/tailr1.cpp` 的 `tailr1_function`，PASS-ORDER #4）

判据（全结构，fail-closed）：
- 纯标量自递归：单 int 形参、int 返回；无捕获/handler/生成器/EH 区域；全部槽 int、
  被引用 vreg 必须 int/bool；函数恰好 3 块（入口条件块 → {递归块, 基例块}，两块各
  以 Return 结束），≤64 条指令；**函数体内不允许 StoreSlot/SlotAddr**（只接纯表达式
  形状，避免多个逻辑递归层共享临时槽的写后读歧义）；
- 指令白名单：纯算术（Add/Sub/Mul/位运算）+ 槽读 + 常量 + 全局读 + Mov/Convert
  （int/bool 之间）；任何可能抛异常的指令（Div/Mod/Pow、浮点转换、任何其它调用）
  整函数拒绝 —— 重排/延迟执行会改变异常时序；
- 入口条件必须是「参数槽 < / <= 常量 K」且真边去基例块：沿 k 递减一定落到基例、
  不会跳过（k≥1；K 限制在 INT64 两端的半区内防 `n-k` 溢出）；
- 递归块恰好 2 个自调用（`call.direct` 到自身），两个返回值都只用于返回值的
  加法树（Bin.Add，Mov 透明）；尾调用结果全函数只被用一次；
- 其中一个自调用的实参 = `参数槽 - k`（k 为正整数常量）→ 尾模调用；两个都满足
  时取 k 大的（循环次数少）。

变换：`f(n): acc=0; loop: if n<K: return acc+base(n); A(n) 照算; acc+=A(n);
n-=k; goto loop`。实现要点：入口块拆成 preheader（acc=0）+ loop head（条件检查
原样搬移），递归块里删掉尾调用、把加法树中它的操作数换成 acc 读，基例块 return
前加 `acc + base`；新增 1 个 int 槽。全部改动都在 IR 层，不改后端。

`levels>=2`（`PYADAMAS_TAILR1=2..8`）：在变换后的**唯一**自调用点上继续内联，
且**每一层都用最初那份 4 块 TRMA 体做内联源**（不是已膨胀的当前函数）——代码量
每层线性 +~5 块/+23 条（4→9→19…块，asm 512→962 行）；若用当前函数当快照，块数
每层翻倍（4→9→19→39→79），fib 实测 asm 2426 行、墙钟直接崩到 14.1ms。

门控与注册：`PYADAMAS_TAILR1`（env，默认 0；已进 modcache 键与 config_registry）、
`PYADAMAS_TAILR1_DBG`（诊断）。默认 0 时 `optimize_ir` 不进入该遍，产物与
R53 基线**逐字节相同**（12 基准 + 6 realistic 的 `asm -O2` md5 全同）。

## 3. 语义等价验证（全部实跑）

| 检查 | 结果 |
|---|---|
| 全量 difftest（`PYADAMAS_TAILR1=1`，-O0 vs -O2） | **744 用例 / 0 不一致** |
| 定向用例（fib 0..35、f3=f(n-1)+f(n-2)+7、wrap=…+INT64_MAX 反复回绕、`deep(300000)` 深递归） | -O0 与 TRMA -O2 **stdout 逐字节相同**；deep 两侧都抛**可捕获 RecursionError** |
| 未命中形状（单边递归 `lin`） | 不变化（逐字节） |
| 默认关（未设 env）产物 | 12+6 基准 asm **18/18 逐字节相同**；全量测试/闸门见 §6 |

语义上唯一可观测差异：栈深度（一次调用覆盖 ~n/k 层逻辑递归），与 self_unroll 同类
（docs/arch/112 §2.1 的口径：纯内联、帧数变化，不改输出/异常类型/rc）；本遍是纯 IR
变换 + 内联，不消除递归（`deep(300000)` 仍 RecursionError 可证）。

## 4. 归因：为什么 TRMA 在 pa 上不快

1. **每节点成本对比**（fib 总节点数 7.05M）：
   * 现状 L0：70.66M / 7.05M ≈ **10.0 Ir/节点**，误预测 0.101/节点、调用 1.72M；
   * TRMA L1：98.94M / 7.05M ≈ **14.0 Ir/节点**，误预测 0.174/节点、调用 **3.52M**；
   * C++ -O2：56.41M / 7.05M ≈ **8.0 Ir/节点**，误预测 0.078/节点、调用 ~0.30M。
   TRMA 把「一半调用」换成「每轮循环」，但 pa 的循环每轮要付：条件分支 + 槽
   store/load（n、acc）+ 调用实参准备 + 调用后的结果在**跨调用**期间溢出到栈
   （`movq %rax,72(%rsp)` 后再 `movq 72(%rsp),%rax`）。而现状的 1.72M 次调用里，
   叶子（n<2）已走**无帧快路径**（`cmpq $2,%rdi; jl` 在 push 之前），非叶子才付
   ~9–16 Ir 的序言/尾声。**省一次调用的收益 < 加一轮循环的成本**，这是判负的
   结构性原因，与层数无关（L2..L8 调用数 1.35M→76k 一路下降，Ir 87.4→75.1M 仍
   始终高于 L0 的 70.7M）。
2. **C++ 为什么能赢**（fabric）：`tailr1` 之后 IPA 递归内联把函数变成 7 层循环，
   但总代码仅 314 行 —— SSA/PHI 让 `n`/`acc` 常驻寄存器、每轮只有
   `call; add; sub; cmp; jne` 5–6 条；pa 的槽式 IR 每多一层嵌套就多出
   store/load 与块间跳转，L2 的内层循环实测 12 条/轮（其中 4 条是跨调用溢出）。
3. **为什么加层数不能翻盘**：L8 调用数已降到 75.6k（比现状少 23×），Ir 也只降到
   75.1M —— 但每节点成本升到 ~10.5 并伴随代码膨胀；pin 1.52 反而比 L2 更差。
   即「调用数」这个杠杆已经饱和，瓶颈转移到每轮循环的槽式代码与取指。

## 5. 对照实验（未进树的判负记录）：classic 递归内联深度

用「每一层都以内联**原始未展开体**为源」的 classic 递归内联（代码量每层 ×2 线性）
替代 self_unroll 的层数机制（后者 layer2 用已膨胀快照）：

| depth | Ir | 条件误预测 | 调用数 | asm 行 | pin 墙钟 |
|---|---|---|---|---|---|
| 现状 L0（self_unroll2） | 70.66M | 710,844 | 1.72M | 896 | **10.40ms** |
| 4 | 68.07M | 593,576 | ~? | 1,304 | 10.59ms |
| 5 | 63.83M | 464,983 | ~? | 2,120 | 10.68ms（窗口内 L0 10.40） |

静态指标（Ir/误预测）都优于现状，墙钟却不变/更差：**代码膨胀（896→2120 行）抵消
了调用数收益**（I-cache/取指带宽开始反噬）。这进一步说明：pa 在 fib 上的剩余差距
不是单一「调用太多」，而是「每节点代码 + 序言」的整体，靠 IR 层复制/改写已到边界。

## 6. 验证与闸门（默认关）

- `PYADAMAS_TAILR1=1`：difftest 全量 **744/0**；12+6 基准仅 fib 产物变化。
- 默认关：12+6 基准 `asm -O2` 与 R53 基线（master 821b4887 的 build/lead）**逐字节相同**；
  全量闸门 `bash tools/checkall.sh --merge --full --base 821b4887`（私有构建目录）结果见
  §6.1（本轮 gate 记录）。
- 负结论：**不默认开**；不建议沿「减少 fib 调用数」继续（本遍与 recursive-inline
  depth 两种机制撞同一堵墙）。`PYADAMAS_TAILR1` 保留为实验开关。

### 6.1 T5 结果（私有 build + 私有 SUITE_BUILD_DIR，`--no-build`）

**TOTAL 10:24.64，结果：全部通过。**

| 闸门 | 结果 |
|---|---|
| suite | PASS 64.83s：全量 **814 ran ok / 0 失败** |
| difftest | PASS 41.77s：**744 用例 / 0 不一致** |
| check_size / binary_size | PASS |
| win64_target | PASS 4.26s（asm 8 + COFF build 3 + PE32+ 链接 + wine 12 例输出逐字节） |
| mn_skeleton | PASS 4.39s |
| netbench | PASS 53.14s（A/B M=1,4,8 ×7 + 缩放 + 稳定性 ×10） |
| selfhost-ast | PASS 30.70s：**740/740** |
| selfhost-check | PASS 39.15s：**878/878** |
| selfhost-canonical | PASS 77.42s：**canonical 417/417**（429,343 行 asm） |
| selfhost-e2e / io | PASS：36/0 + neg 26/0；io 10/10/10/10/3 |
| fixedpoint | PASS 146.60s：**P1==P2、stage2==stage3、行为等价 43/48** |
| cache_key | PASS 55.54s（含新登记的 `PYADAMAS_TAILR1` 翻转必 miss） |
| bench-12x4 | PASS 10.47s：48/48 输出逐字节 |
| pin-realistic | PASS 53.56s |
| git-status | PASS：0 项变更 |
| vect-variants / perf-baseline | **SKIP**：本机 perf 不可用（与代码无关） |

注：本轮首次（拆分前）T5 曾因 `src/opt/inline.cpp` 1287 行触发 check_size 硬限而 FAIL；
按仓库「≤1200 行」纪律把 TRMA 段拆成 `src/opt/tailr1.cpp`（并把 `InlineFacts`/
`analyze_callee`/`inline_at` 从 inline.cpp 匿名命名空间提升到 `optdetail` 以复用）后复跑
即上表全绿；默认关路径的 12+6 基准产物在拆分前后各验证一次**逐字节相同**。

## 7. 建议下一步（含风险评级）

1. **唯一能量级达标的方向**：常数系数线性递推 → 迭代状态机。`f(n)=a*f(n-1)+b*f(n-2)+c`
   且基例为常量 ⇒ 双累加器 O(n) 迭代，零递归（fib 可到 ~2M Ir，pa/C++ 预计 **≈0.3**）。
   **风险**：消除递归 ⇒ 不再有 RecursionError（traceback/异常可观测），与
   历史 docs/perf/03（已移除；尾调用消除因可观测语义判负）同一条纪律冲突 → 必须 lead 拍板 +
   language.md 语义面确认，**不建议默认**。
2. 若死守递归语义：只能改后端（调用约定/RA）——1.72M 次调用的序言 + 跨调用结果
   溢出约 27M Ir（38%），预估空间 −5~8%，**到不了 ≤1.2**，且是高风险大改。
3. 接受 fib 1.32–1.34 现状，把 R54 剩余预算放到其它基准/覆盖（本遍判负结论已给出
   量级依据，可避免下一轮重复投入）。

## 8. 复现

```bash
WT=/src/luo-proj/.wt/p424-fibtail; B=$WT/build/pyadamas
# TRMA 命中/层级
PYADAMAS_TAILR1=2 PYADAMAS_TAILR1_DBG=1 PYADAMAS_CACHE_DIR=/tmp/c1 \
  $B build -O2 --rebuild -o /tmp/fib2 $WT/bench/compare/fib.py
# 默认关 vs 开：逐字节对照
$B asm -O2 $WT/bench/compare/fib.py > /tmp/off.s
PYADAMAS_TAILR1=1 PYADAMAS_CACHE_DIR=/tmp/c2 $B asm -O2 $WT/bench/compare/fib.py > /tmp/on.s
# 语义等价（-O0 vs TRMA -O2）与 difftest
PYADAMAS_TAILR1=1 PYADAMAS_TEST_JOBS=8 bash tools/difftest.sh $WT/build/pyadamas
# 测量
g++ -O2 -std=c++17 -o /tmp/fib_cpp $WT/bench/compare/fib.cpp
python3 tools/pin_ab.py 15 auto CPP=/tmp/fib_cpp L0=/tmp/fibL0 L1=/tmp/fib1
```
