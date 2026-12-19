# R20 — 2-lane 向量循环的奇余元素改「单 lane 标量体」发射（PYADAMAS_VECT_TAIL_SCALAR，默认开）（2026-12-10）

> 结论：nbody（bench/compare/nbody.py，N=50000）callgrind Ir **45,912,565 → 42,162,570**
> （**−8.168%，−3,750,000**）；其余 11 个基准的生成 asm/二进制**逐字节不变**。
> 改动只在 SSE2 2-lane 向量化的「奇余 1 个元素」尾处理：从前用 hi-only 2-lane 体
> 再发一遍（lane0 是上一次已处理过的元素，白算一半、还要 movhlps 抽高 lane），
> 现在用单 lane 标量体按原始 IR 顺序发射（入口守卫已证完 kind/len/界内）。
> `=0` 时 nbody asm 与基线逐字节相同。

## 0. 口径

- 基线：`8bf87e57`（R19 合并），对照编译器 `build/lead/pyadamas`（Release -O2）。
- 改动的编译器：私有构建 `/tmp/nbp/build/pyadamas`（同 flags，**未碰 build/lead**）。
- Ir：`valgrind --tool=callgrind`（3.26）。12 基准 = `bench/compare/*.py` 的 12 个
  `build --rebuild -O2` 产物；Ir 读数抖动约 ±50（同一二进制重复跑也会有，来自启动路径
  ASLR/哈希顺序），故其它基准的 ±50 视为噪声（其二进制逐字节相同）。
- 墙钟：`taskset` 绑核、A/B 交替、min-of-N。

## 1. 动机：hi-only 奇尾的成本

R5（`docs/arch/35-r5-tail-fast.md`）把「2-lane 覆盖不到的余 1 个元素」从「逐元素全检查的
标量体」改成 hi-only 2-lane 体：复用入口守卫结论，但代价是**把一次完整的 2-lane 迭代
再跑一遍**（lane0 = 上一次已处理过的元素，结果丢弃），再抽高 lane 写回。于是奇尾的
每条指令成本约为成对路径的 2 倍：

| 循环（nbody） | 成对体 | hi-only 奇尾（改前） | 单 lane 标量尾（改后） |
|---|---|---|---|
| j 循环（pair（i,j=4）） | 2 pair/95 Ir = 47.5/pair | **89 Ir** | **60 Ir**（−29） |
| position-update（i=4） | 2 元素/41 Ir = 20.5/元素 | **37 Ir** | **20 Ir**（−17） |

nbody 每 step 有 2 个 j 奇尾 + 1 个 posupd 奇尾 → 奇尾合计 215 → 140 Ir/step
（−75/step，−3.75M/50000 step）。

## 2. 改动（两个方法 + 一处发射点 + 开关/缓存键/注册表）

- `src/backend/vect_planner_body.cpp`：
  - `Loop::tf_scalar_ok()`：纯 IR/角色/类型判据。白名单：`Skip`、`Load`(float)、
    `Bin`(float Add/Sub/Mul/Div，或 `CallRt MathSqrt` 且输入已被 `compute_nonneg`
    证明不 <0)、`MapStore`(float)、`AccStore`(float)；出现归约 `RedStore`、int 值、
    Cmp、Convert、不变量步长形状等一律返回 false（**回退 hi-only 尾，产物与改动前
    逐字节相同**）。同时预检发射期需要的寄存器（`tmp_reg`/`xmm_of` 均已分配）。
  - `Loop::emit_body_scalar()`：按原始 IR 顺序发射单 lane 体。地址 = 守卫阶段已备好的
    `base`（含 inv*8）+ `JREG`（coef==1，scale 8）或 `kreg[coef]`（coef>1，K=coef*8*j）
    + `off*8`，与 2-lane 发射器同一份仿射寻址，只是每访问只发一条 `movsd`；
    标量算术 `addsd/subsd/mulsd/divsd`；sqrt 用 `sqrtsd`（非负证明已在，标量路径不会
    抛 ValueError）；`AccStore` = 配对 Load 已把 t 装进低 lane，这里只 `t ±= e` 再写回
    （与标量原循环逐位一致）。
- `src/backend/vect_planner_loop.cpp`：`tf_odd` 分派处，`L.tf_scalar` 时走标量体
  （进入时 JREG == n-1、K == coef*8*(n-1)，两条来路——入口 trip==1 分派、成对循环
  退出 j+1==n——都已就位），发完 `JREG += 1` 再跳 `tf_red`；否则原 hi-only 路径
  （含 `tf_redo` 的 sqrt 回退）逐字节不变。
- 开关 `PYADAMAS_VECT_TAIL_SCALAR`（默认开，`=0` 逐字节回退）：
  `driver/build_cache.cpp` 的 codegen 指纹已登记（避免 modcache 串味——实测过
  「先默认 build、再 `=0` build」会命中前者的模块缓存，登记后身份隔离）；
  `tools/config_registry.def` 已登记（`check_config_registry.py` OK）。
- 语义钉子：`tests/run/vect_tail_scalar.py`（奇 trip float map + sqrt、coef=7
  跨步 map、coef=1 连续 map、trip==1 入口分派、coef==0 重复地址累加；全部输出
  `float.hex()`，与 CPython 逐位可比）。

## 3. 实测

### 3.1 nbody Ir 分项（callgrind，N=50000，每 step）

| 段 | 改前 | 改后 | Δ |
|---|---|---|---|
| j 循环（源码行 `for j in ...` 归因，含守卫/成对体/2 个奇尾） | 37,800,000 | 34,900,000 | **−2,900,000（−58/step）** |
| position-update（源码行 `for i in range(5)`，含奇尾） | 7,600,000 | 6,750,000 | **−850,000（−17/step）** |
| 其它（step 循环/prologue/energy） | ~515,000 | ~512,000 | ±0 |
| **总计** | **45,912,565** | **42,162,570** | **−3,749,995（−8.168%）** |

### 3.2 其它 11 基准：产物逐字节不变

`asm -O2` 12 例逐字节比对：11 例 SAME；只有 nbody DIFF。`build --rebuild -O2` 的
可执行文件同样 11 例逐字节相同（各例 Ir 差异 ≤49，为同二进制重复测量的抖动）。
`PYADAMAS_VECT_TAIL_SCALAR=0` 时 nbody asm 与 `build/lead` 基线**逐字节相同**。

### 3.3 墙钟（绑核 A/B，交替，30 轮，同窗口）

`taskset -c 43`，基线二进制 vs 新二进制，交替 30 轮：min **8.705 → 8.504 ms（−2.3%）**、
中位 9.530 → 8.882 ms（−6.8%）。机器 loadavg ≈ 26（48 核）噪声大，方向与 Ir 一致；
以 Ir 为准，建议 lead 在安静窗口复测。

## 4. 验证

- diffest（`PYADAMAS_TEST_JOBS=8 bash tools/difftest.sh /tmp/nbp/build/pyadamas`）：
  **720 个用例，0 个不一致**（-O0 vs -O2，改动的路径全部只在 -O2 生效）。
- suite（`bash tests/run_tests.sh /tmp/nbp/build /tmp/nbp/build/pyadamas`）：见 §4 表。
- 定向对拍（`tests/run/vect_tail_scalar.py`）：新 -O2 == 新 -O0 == 基线 -O2，浮点**逐位一致**。
- `python3 tools/check_config_registry.py`：OK（新开关已登记且缓存键命中）。
- nbody 输出：基线 `-928502048`，新编译器 `-928502048`（逐字节一致）。

| 闸门 | 结果 |
|---|---|
| difftest（full） | 720/0 |
| suite（full） | 791/0（含新增钉子；exit 0） |
| 12 基准 asm | 11/12 逐字节相同，nbody 命中 |
| `=0` 回退 | nbody asm 与基线逐字节相同 |
| 12 基准输出 | 全部一致（bench-12x4 由 lead 复跑） |

## 5. 风险 / 未验证

- 标量尾依赖入口守卫已证的「kind/len/界内」；新增路径只发**无检查**的 `movsd` 访问。
  判据保守：只放行 float map（Load/Bin/MapStore/AccStore）；归约/int 值/Cmp/Convert/
  步长一律回退 hi-only，等价于改动前行为。
- `emit_body_scalar()` 在 `tf_scalar_ok()` 成立后不应失败（与 `emit_body` 同一「dry-run
  完备」契约）；内部仍有防御性 `return false`。
- 未跑：ASan（未改 runtime，无需）；net 门禁（与网络无关）；12 基准墙钟的全量 A/B
  （建议 lead 在安静窗口复跑 nbody 墙钟，Ir 已确定下降）。

## 6. 文件 / 代码组织

- `src/backend/vect_planner.h`：`Loop::tf_scalar` + 两个方法声明（+注释）。
- `src/backend/vect_planner_body.cpp`：门控 + `tf_scalar_ok` + `emit_body_scalar`（+~150 行）。
- `src/backend/vect_planner_loop.cpp`：`tf_scalar` 计算 + `tf_odd` 分派（约 +20 行，原路径保留）。
- `src/driver/build_cache.cpp`：缓存指纹 +1 行；`tools/config_registry.def` +1 行；
  `tests/run/vect_tail_scalar.py` 新钉子；`docs/experiment-switches.md` 结账行。

## 7. 与「常量 trip 展开」负结论的关系

同一轮先验证了任务书里的另一条路（把 posupd 的 trip=5 常量展开成直线标量代码）：
实测 **+39.0% Ir**（45.91M → 63.81M，展开绕过 2-lane 向量化 + 逐访问检查无法消），
判负归档在 `docs/arch/r20-nbody-posupd.md`。本改动保留了向量化，只换掉奇余那 1 个元素
的发射方式，因此没有那个退化。
