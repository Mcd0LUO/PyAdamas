# R21：组件轴 SLP（`PYADAMAS_VECT_SLP`，默认开）——nbody 位置更新循环 133→81 Ir/step

> 结论：通用向量化器的 lane 轴一直是「循环迭代」，coef>1 的跨步访问在 SSE2 上
> 每 lane 要两次标量 `movsd` + `unpcklpd` 打包、写出要两条标量 store（没有
> gather/scatter）。对「循环体由 K 条结构完全相同、只有元素偏移差 1 的语句组成」
> 的形状，本轮把 lane 轴换成**组件偏移轴**：相邻两条语句合成一条 2-lane packed
> 操作（相邻地址 `movupd` 装载/写出 + packed 算术）。nbody 的 position-update
> 循环（`for i in range(5): b[i*7+k] += dt*b[i*7+3+k]`，k=0,1,2）命中，Ir
> **42,167,175 → 39,567,143（−6.166%）**；其余 17 个基准产物逐字节不变。
> 墙钟（pin CPU24，min-of-41）：8.57 → **8.29 ms（−3.3%）**，方向与 Ir 一致。

## 0. 口径

- 基线：`ea489d02`（R20 合并），编译器 `build/lead/pyadamas`（Release -O2 无 -g）；
  本分支私有构建 `build/nb2/pyadamas`（同配置，只含本改动）。
- Ir：`valgrind --tool=callgrind --dump-instr=yes`（3.26），逐指令计数与
  `objdump -d` 按函数内地址 join 后按段求和，误差 0（advance_1 段：
  基线 41,800,000 / 新 39,200,000，×50000 步 = 每步 836 / 784）。
- 源码 `bench/compare/nbody.py`，N=50000。

## 1. 为什么是组件轴（对 nbody posupd 的实测构成）

基线 posupd（`for i in range(5)` 更新 3 个分量）是 SSE2 2-lane 向量化循环：
每轮 2 个 i、3 个分量各自 gather（2×movsd+unpcklpd）/scatter（movsd+movhlps+
movsd），每轮 41 条 + 固定前奏/奇尾，合计 **133 Ir/step（6.65M）**；
C++（g++ -O2）完全展开后 61 Ir/step（每更新 4 条）。

组件轴 SLP 换轴后每步是：前奏 13 条（入口 j==0 检查 2、list kind 4、len 2、
data ptr 1、3 份 dt 广播 6）+ 展开 5 份 × 12 条 + 出口 2 条 = **81 Ir/step**
（4.05M，−39%）。每份 12 条：packed xy 6 条（movupd pos / movupd vel /
movapd dt / mulpd / addpd / movupd 写回）+ 标量 z 6 条。

## 2. 判据（全是 IR 结构，无基准名/形状特判）

命中要求（`src/backend/vect_planner_slp.cpp` 的 `slp_plan`）：

1. 循环 trip 与起点都是编译期常量：上界操作数 `n_op` 是立即数 HI；归纳槽在
   循环外的每一处写入都解析到同一个 `ConstInt` LO；`1 <= HI-LO <= 8`；
2. 体块内除末尾回 `cond`/`incr` 的跳转外无跳转（展开假定线性执行）；
3. 所有下标访问同属一个仿射族：同 list 键、同 `coef>1`、同 inv；
4. 角色只允许 Load/Bin/MapStore，且都是 float `IrOp::Bin` 的 add/sub/mul/div；
   无归约/累加写/不变量步长/sqrt/Convert/Cmp/整数中间值；
5. 写语句按偏移排序后，相邻（差 1）两条的值表达式结构完全相同：只有
   VecF 下标访问的偏移整体 +1、不变操作数必须同来源（同槽未写装载 / 同位
   模式常量 / 同一 vreg）；CSE 归并过的值保守跳过；
6. 两条语句在发射序（role != Skip 的体块位置序）里各自连续成段、lane0 段
   紧跟 lane1 段之前（两段之间只有它们自己的装载/算术，没有写）；
7. 跨 lane 依赖：lane1 的每个装载偏移 != lane0 的唯一写偏移；
8. lane1 定义的每个值只被 lane1 内部的指令使用（体块外/其它指令使用 →
   放弃）。

命中后：入口守卫 `j == LO`（失败跳标量尾），循环体复制 trip 份（每份地址
位移是编译期常量，不再需要运行期跨步计数器），末尾 `j = HI` 后 `jmp cond`。

语义等价（构造性）：两条语句是同一表达式 DAG 的两次拷贝、只有偏移差 1；
SLP 只把 lane1 的写提前到 lane0 写的位置、lane1 的读提前到 packed 装载位置。
判据 6/7 恰好排掉所有可观测的读写次序差异；其余逐 lane IEEE 运算（含运算
顺序）与标量逐位一致。

## 3. 实测

| 项目 | 基线 | R21 | 变化 |
|---|---|---|---|
| nbody 总 Ir | 42,167,175 | **39,567,143** | **−6.166%** |
| nbody 每步 Ir | 836 | **784** | −52 |
| posupd 段 | 133 | **81** | −39% |
| 其余 17 个基准产物 | — | 逐字节相同 | 0 |
| nbody 墙钟（pin，min-of-41） | 8.57 ms | **8.29 ms** | −3.3% |

- 其余 17 例（12 classic + 6 realistic，`spectral_norm` 文件名口径）：
  `default` 与 `PYADAMAS_VECT_SLP=0` 的 asm 逐字节相同，也与 `build/lead`
  基线编译器 asm 逐字节相同（本改动只命中 nbody）。
- nbody 的 `PYADAMAS_VECT_SLP=0` 产物与基线编译器 asm 逐字节相同。
- 闸门：suite **798/0**（含新用例）、difftest **728/0**；`check_structure`/`check_config_registry`/`check_docs_links` 绿。
- 新用例 `tests/run/vect_slp_components.py`（CPython 逐字节）：正向命中
  （3 组件 stride 7 / 2 组件 / 非零起点 range(2,6) / trip=1）、跨语句写后读
  依赖（必须拒绝）、trip=9 超上限、运行期 trip、int 元素、两 list 形态。

## 4. 限制与后续（本轮不动点）

- 只支持「常量 trip + 常量起点 + 单一仿射族」：nbody 的 j 循环（coef 0/7
  混合、共享标量子图 `d2/mag`）不适用；把它 SLP 化需要「标量子图广播」轴
  选择，估算收益也不大（当前 2-lane 已摊薄算术，换轴后每 j ≈ 49 vs 47.5）。
- 只配对连续组的前一对/前几对，余 1 个分量走标量（3 分量形状的最优 2+1）。
- posupd 剩余 81/step：前奏 13（内含 3 份 dt 广播共 6 条 —— 同槽装载未去重）、
  每分量标量 z 的 6 条（mul 的 `movapd dt` 是分配器左操作数复用规则的副产品）。
  再去重同槽不变量预计再省 ~4/step（−0.5%），收益小、留作后续。

## 5. 开关 / 缓存 / 越界

- 开关 `PYADAMAS_VECT_SLP`（默认开；`=0` 逐字节回退），已进
  `tools/config_registry.def`（experimental/key）与 `src/driver/build_cache.cpp`
  缓存键。
- 只改 `src/backend/vect_planner{,_loop,_body}.{h,cpp}` + 新增
  `src/backend/vect_planner_slp.cpp`（`slp_plan` 与展开入口/出口小发射器；
  `vect_planner_loop.cpp` 已到 1200 行硬限，拆出后 1198 行）+ `vect_hoist.{h,cpp}`
  + `CMakeLists.txt` + 缓存键/注册表/文档/一个用例；未碰 `runtime/`（无需 ASan）、
  未碰 `build/lead`、未 push。