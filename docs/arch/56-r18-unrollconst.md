# 56 — R18 常量 trip count 循环全展开（`PYADAMAS_UNROLL_CONST`，默认开）

> 目标（R17 §3 给下一轮的杠杆）：nbody 的 `for i in range(5)` 上界/步长都是编译期
> 常量，gcc 完全展开成直线代码；pa 每轮仍付「i 循环守卫 + 归纳变量重算 + i 派生
> 下标重算」约 13.15M Ir（21.2%）。本 pass 在 IR 层把这类外层计数循环展开成直线
> 代码，每轮归纳变量代入常量。

## 1. 判据（全结构性，无基准名/形状特判）

- 头块 H 以 branch 结尾，前一条是 cmp，一侧是本块内 `load.slot(IV)`，另一侧可静态
  求值为 int 常量 HI；
- H 的循环外前驱唯一（P），P 到 H 的边上 IV 的最后一次写是编译期常量 LO；LICM 插在
  头块前的 preheader（不写 IV）沿「每级唯一前驱」上溯跳过；
- 回边唯一：以 `jump H` 结尾的块的自然循环（反向可达、不穿过 H）包含体入口且不含出口；
  全循环体里对 IV 的唯一写是回边块里的 `IV = load IV ± STEP`（STEP 可折叠、非 0）；
- 头块 true 后继 = 体入口，false 后继 = 唯一出口 E；E 只有 H 一个前驱（有 break/多出口
  的循环不动；continue 回边块可以，复制时映射到下一份）；
- 循环体内定义的 vreg 不得在循环外使用；头块内除 IV load/cmp/branch 外只能有纯指令且
  结果只用于头块；IV 槽必须整型/非拥有/非 unknown，函数无 SlotAddr/无 handler、非生成器；
- 用 i64 精确模拟条件得到 trip n 与每轮 IV 值；要求 `1<=n<=8`、循环体 ≤260 条、一次展开
  新增 ≤1100 条、函数总量 ≤9000 条；
- **只展开体里还套着循环的外层循环**（循环体内部子图有环）。最内层循环通常正是后端
  2-lane 向量化的对象，IR 层拆直会退化成逐元素全检查的标量体（nbody j 循环实测 Ir
  +190%）；外层展开把内层的起始值/边界/不变量下标变成常量，内层循环本身仍交给向量化。

## 2. 变换

循环体（含回边块，删掉对 IV 的那条写）复制 n 份；每份里 `load.slot(IV)` 就地改成对应
常量（同 vreg 同类型），后续 fold 把 i 派生下标全部折成常量；迭代末尾的边指向下一份
（最后一份指向 E），P 的边指向第一份；循环外若仍读 IV，在 E 开头补 `IV = LO + n*STEP`。
第一份就地改写、第 2..n 份追加块表末尾；原 H 不可达，由 forward_slot_loads#2 的
prune_unreachable 清掉。`=0` 时 pass 不进入，产物逐字节回退。

## 3. 配套后端修复：仿射基址守卫的 coef==0 部分单独守

展开后 i 派生的下标是 **ConstInt**（仿射 coef==0），会与内层 j 循环 coef=7 的访问落进
同一个仿射基址键（键 = 逻辑数组 + inv，inv 都是 kNoReg）。基址上界守卫原来把两者合并成
`coef*(n-1)+off_max`，等于把常量下标的 off 也乘上 coef：nbody 副本 i=1 变成恒失败的
`len>41`（实际 7*4+6=34），内层循环整段退标量（实测 Ir 121.7M，比基线 61.3M 更差）。
修复：`AffBase::off_max_c0` 单独记录 coef==0 访问的 off 上界，混合基址在跨步守卫之外补一次
`0<=inv+off<len` 的区间守卫（与 n 无关）。该修复只在「同键既有 coef==0 又有 coef>0 访问」
时改变 asm；nbody `=0` 与改动前二进制逐字节相同，其余 11 基准 Ir 变化 ≤ 0.0001%。

## 4. 实测

口径：callgrind Ir（`--tool=callgrind`，N=50000 原始基准，确定性），lead 基线 build/lead
vs 本分支私有构建 build/r18（同机）。

| 用例 | 基线 Ir | R18 Ir | 变化 |
|---|---|---|---|
| **nbody** | 61,310,902 | 48,013,086 | **−21.69%** |
| 其余 11 基准 | — | — | ±0.00%（最大 ±23 条，含 sieve/wordfreq/nqueens/collatz/spectral/fib/matmul/binary_trees/fannkuch/fasta/mandelbrot） |

- 墙钟（nbody N=50000，pin 核交替 min-of-31；机器 loadavg≈12 噪声大）：6 次测量比值
  0.87/0.91/0.94/0.95/1.08/1.14，中位 **0.94（−6%）**；方向与 Ir 一致，绝对值受租户负载影响。
- 静态：advance_1 asm 1.6k→5.6k 行（5 份直线代码），热循环仍在 I-cache 内。
- 编译期：pass 的全局分析改用稠密 vector + 每候选一次线性扫描（原版用两张全局
  unordered_map，实测无命中模块编译 +5~7%）；最终 nqueens 编译中位 93ms vs 91ms（≤2%，含链接）。
- 中性性：sieve/wordfreq/nqueens/mandelbrot 在 `=0` 与默认下产物逐字节相同（pass 无命中）；
  nbody 的 `=0` 产物与 lead 基线逐字节相同。
- 净效果：i 循环下标重算/守卫的 ~13M Ir 全部消失，j 循环的 2-lane 向量化保持
  （每份 j 循环起点/边界成为常量，sqrtpd/sqrtsd 数量与基线同口径）。

## 5. 验证与风险

- full suite **784/0**（含新增 `tests/run/unroll_const_range.py`）；difftest **714/0**；
  `PYADAMAS_VERIFY_IR=2` 通过；`=0` 与基线二进制逐字节相同（nbody）。
- 覆盖：升/降步长、空 range、循环后变量值、体内改循环变量、continue、for-else、
  嵌套常量循环 + 内层 break、体内 raise、append 副作用、常量下标读写、while 常量 trip。
- 风险：只展开外层循环意味着最内层常量循环没有收益（这是刻意的，向量化优先）；
  展开预算按函数总量封顶（≤9000 条），大函数里会跳过超预算的循环；
  trip=1 允许展开（不增代码，去一次守卫）。
