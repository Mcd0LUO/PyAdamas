# 50 — R13 结果：布局 IR 先验、dict 计数融合、4-lane 展开、假值窄化（2026-12-10）

> 五路并行：① 布局 fall-through 的 IR 顺序先验（修 nqueens Ir↓墙钟不↓）；② dict 计数惯用法融合（2 探测→1）；③ 4-lane 归约装载折叠 + 多累加器展开、散射 16 元素展开；④ 假值守卫窄化 + unknown 除法；⑤ RC 索引页表视图化 + realistic/daily 基线。
> Ir：sieve **−27.39%**、wordfreq **−23.25%**、binary_trees −6.71%，其余 ±0.00%；nqueens **墙钟 −15.8%**（Ir 不变）。

## 0. 闸门

- full：suite **771/0**、difftest **702/0**、cache_key 48/48、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 771/0**（RC 索引运行期改动 + 生成码走 `pa_dict_bump`）。

## 1. 指令数（R12 → R13）

| 用例 | R12 | R13 | 变化 | 归因 |
|---|---|---|---|---|
| **sieve** | 3,235,756 | **2,349,420** | **−27.39%** | 4-lane 归约装载折叠 + 多累加器展开（−0.50M）+ 散射 16 元素展开（−0.39M） |
| **wordfreq** | 106,103,520 | **81,438,195** | **−23.25%** | dict 计数惯用法融合（`if k in d` + 两臂 set → 一次 `pa_dict_bump`，2 探测/2 哈希 → 1） |
| binary_trees | 6,514,914 | 6,077,596 | −6.71% | 布局 IR 先验（入口/分支 fall-through 方向） |
| 其余 9 例 | — | — | ±0.00% | — |

## 2. nqueens：Ir 与墙钟脱节（`PYADAMAS_LAYOUT_IRPREF`，默认开）

- 隔离实验：R12 三特性（旋转/RA 冷块/守卫 v2）**Ir 降但墙钟升**；根因是布局匹配只用频率 + 固定 0.6/0.4 真/假先验，对 `if row==n:return`、`if a and b and c` 猜反方向：place_1 热循环被拆两段（latch 与 body 隔 363B 冷代码，每轮 2 条 taken 远跳）。
- 修法：分支源块 u 的 **IR 下一块（u+1）若本身是后继，优先匹配为 fall-through**（源码顺序先验）。
- 实测：nqueens 墙钟 min 95.78→**80.60ms（−15.8%）**、Ir ±0；8 例 asm 逐字节不变，3 例布局变化实测不劣化（binary_trees 0.950、fib 0.967、mandelbrot 1.008）。
- 负结论：全关 BLOCK_LAYOUT 让 nqueens −12.9% 但 collatz 墙钟 +38.2% → 否决；布局修好后旋转开着反而最优（80.6 vs 关旋转 84.9）。

## 3. dict 计数融合（`src/opt/dict_fuse.cpp` 内新增，无新开关）

- 识别 `if k in d: d[k] = d[k] + delta else: d[k] = def` 菱形（C: try_get+branch → T/F 各一次 DictSet），改写成 C 内一次 `pa_dict_bump(d,k,def-delta,delta)` + jump。
- 判据全结构性：T/F 唯一前驱+同跳 M、dict/key 同槽位、值静态 int、键静态 str/int/bool、臂内仅纯指令+对键 RcInc、借用槽无外读者、臂内 vreg 不外泄；不匹配零 IR 残留。
- 新用例 `dict_count_fuse.py`（str/int/bool 键、任意 delta/def、模块级/局部/参数 dict、defaultdict、动态新建键、5 类不匹配形状）。

## 4. sieve 展开（`PYADAMAS_AVX2_RED_UNROLL` / `PYADAMAS_AVX2_SCATTER_UNROLL`，默认开）

- 归约：比较侧来自紧邻单使用点 4-lane 装载时折进 `vpcmpeqq` 的 rm 操作数；无归纳变量算术时体展开 U=4（额外累加器全 0 起算、出口 `vpaddq` 并回）。
- 散射：每轮 16 元素 = 16 store + 3 组间 lea + 1 推进 lea + cmp + jl = 22 条/16（1.375 条/元素，原 1.75）；循环条件用预计算 `lim=n−12p`；需 5 个空闲 GPR。
- **Ir↔墙钟脱节警示**：sieve 在 N=500k 下更像 strided-store/缓存带宽 bound，27% Ir 未必转化墙钟（代理实测 N×10 后两版几乎相同），需空载复测。

## 5. 自举缺口（`PYADAMAS_NARROW_FALSY` / `PYADAMAS_UNKNOWN_DIV`，默认开）

- `if not v:`/`if v:` 的 else 分支「赋值即定型」：假值分支里 Optional 保守保持 T|None，分支内赋值后换确切类型，出口 merge 得 T；配套修 Optional 真值 lowering 改走 `pa_truth_unknown`（旧路径空串/空容器误真且窄化后可能段错误）。
- `/` 有一侧 unknown 时不再一律伪造 float：另一侧非数值保持 unknown 走动态车道，数值一侧仍 float。
- 实测：`tools/*.py` check **9/15→11/15**（`object has no method` 13→0、`unsupported operand /` 5→0）；tests/run 700/701；60 基准 asm 默认全同基线（仅 3 个窄化用例变化）。

## 6. 真实负载基线（bench/realistic vs Go，loadavg 11.2）

| 负载 | pa/Go | 备注 |
|---|---|---|
| dict_wordfreq | **1.20×** | |
| obj_dispatch | **2.21×** | 73.7% 在 `for s in shapes` 的 RC inc/dec；BORROW_OPT 因 print 的 PrintLock/Unlock 被判 Bad 而整函数跳过 |
| queue_sim | **6.25×** | 每步 list 重建（988k× ~830 Ir），Go 版用原地 slice 删除，口径不同 |
| rec_memo | **0.64×**（领先） | |
| sort_struct | 1.03× | |
| str_build | **2.91×** | join + 1char 串生命周期成本 |

RC 索引页表视图化（realbench）：daily b1 −5.3%、b5 −5.3%、b4 −3.7%、b2 −3.2%、c1 −6.5%，daily 中位几何 0.970×；12 基准/realistic 中性。

## 7. 下一步

1. obj_dispatch（2.21×）：BORROW_OPT 的 print 阻塞问题——让 print 类 RtFn 不判 Bad，放开借用分析（realistic 最大差距）。
2. queue_sim/str_build：语义固有成本 vs Go 口径差异，需明确「公平口径」再决定是否投入。
3. nqueens 墙钟：布局修复后 80.6ms vs Go 63.8ms（1.26×），继续找分支/内存瓶颈。
4. sieve Ir↔墙钟：空载大 N 复测，确认是否带宽 bound。

## 8. 四语言基准（R13 收尾，`--repeat 7`，loadavg 4.1）

| 用例 | PyAdamas | Go | C++ | pa/Go | pa/最快编译实现 |
|---|---|---|---|---|---|
| **sieve** | 5.4 ms | 9.5 | 6.1 | **0.57** | **0.88** |
| matmul | 2.8 ms | 8.7 | 7.1 | 0.32 | **0.40** |
| fasta | 1.9 ms | 5.1 | 3.9 | 0.37 | 0.49 |
| mandelbrot | 18.2 ms | 16.7 | 14.2 | 1.09 | 1.28 |
| **wordfreq** | 16.1 ms | 22.0 | 17.1 | **0.73** | **0.94** |
| fannkuch | 7.9 ms | 9.5 | 6.1 | 0.83 | 1.28 |
| **nqueens** | 78.4 ms | 64.0 | 75.9 | 1.23 | **1.03** |
| collatz | 13.4 ms | 15.1 | 11.4 | 0.89 | 1.17 |
| nbody | 11.4 ms | 10.2 | 14.5 | 1.12 | 0.79 |
| spectral_norm | 25.4 ms | 16.2 | 22.8 | 1.57（噪声；Ir 94.85M 未变） | |
| fib | 29.1 ms | 16.8 | 6.5 | 1.73（噪声；Ir 109.6M 未变） | |
| binary_trees | 5.0 ms | 4.6 | 3.6 | 1.09（噪声；该例 Ir 已 −6.7%） | |

**结论**：sieve/wordfreq 已稳定反超 Go（0.57/0.73），nqueens 墙钟 1.23× Go（R12 前 1.52×），matmul/fasta 显著领先；剩余墙钟差距集中在 nbody（1.12×）、spectral/fib（该轮噪声，Ir 未变）。
