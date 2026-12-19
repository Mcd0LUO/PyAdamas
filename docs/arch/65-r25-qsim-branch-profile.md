# 65 — R25/qsim6：queue_sim 分支画像与三个判负方向（2026-12-10）

> 目标：queue_sim pa/Go 1.70 → <1.5。**未达成**；本轮产出的是**逐指令分支画像** + 三个方向的实测/判负，
> 以及下轮可直接落地的四个 Ir 缺口（按证据排序）。全部墙钟为 taskset 绑核 min-of-N（机器 loadavg 13–17，
> 绝对秒数偏高，只看同窗相对值）。

## 0. 口径与产物

- 编译：`build/lead/pyadamas`（-O2）编译 `bench/realistic/queue_sim.py`；分支数据 =
  `valgrind --tool=callgrind --branch-sim=yes --dump-instr=yes --collect-jumps=yes`，按地址取 `Bc/Bcm` + `jcnd` 的 taken/exec。
- 基线（R24 收尾）：Ir **409.46M**、Branches **68.56M**、Mispredicts **3.63M (5.3%)**。
- 墙钟基线：pin-min 双跑 `run_realistic.py --rounds 11 queue_sim` = pa **52.06 ms** / Go **30.99 ms** = **1.68×**。

## 1. 逐指令误预测热点（自底向上，Bcm 全量 3,652,841 与 summary 逐位吻合）

| 地址 | 源码 | Bcm | Bc | taken | 说明 |
|---|---|---|---|---|---|
| `+0x4fb9` | `if t % 3 == 0:`（mul-inverse 判定后的 `ja`，跳过 then 块） | **1,454,695** | 5,200,000 | **66.5%** | then = 33.3%，2/3 取；周期 T,N,N 在模拟器里 28% 错 |
| `+0x5191` | `if item[0] + item[1] <= t:`（while 体尾部，取=继续） | **1,274,005** | 6,604,000 | 25.6% | 数据相关循环出口，本质不可静态消除 |
| `+0xca2a` | `pa_rc_dec_heap_slice_fast` 批量释放循环回边 | 309,375 | 1,742,001 | 41.8% | 每次释放的元组数 1–2 个，循环出口 |
| `+0x515f` | `while head < n:` 头（`jge` 跳出口） | 260,002 | 6,890,000 | 4.2% | 头为主、出口罕见 |
| `+0x1f3cf` | `pa_list_self_suffix` 区间/丢前缀循环头 | 258,689 | 988,000 | 26.3% | 988k 次调用 |
| `+0x51b0` | `for t in range(steps)` 回边 | 26,014 | 5,200,000 | 99.5% | 循环出口，1 次/调用，正常 |

函数级 Ir（self）：`simulate` **268.87M（65.7%）**、`pa_rc_dec_heap_slice_fast` **68.04M（16.6%）**、
`pa_list_self_suffix` **58.92M（14.4%）**；三者合计 96.7%。每次 `simulate` 迭代 = 51.7 Ir；
每个被释放的元组 = 39 Ir；每次 self_suffix = 59.6 Ir。

## 2. 关键反证：Go 的误预测**更多**，却快 1.68×

同一份算法 `queue_sim.go`（go build，同机 cachegrind）：

| | Ir | Branches | Mispredicts | 墙钟 |
|---|---|---|---|---|
| PyAdamas | 410.0M | 68.56M | **3.63M (5.3%)** | 52.1 ms |
| Go | 301.1M | 52.76M | **5.67M (10.8%)** | 31.0 ms |

→ R23 的「queue_sim 是误预测瓶颈」归因**不成立**（Go 多 56% 误预测仍快 1.68×；且 2 位 P4 图的
分支模拟器不是硬件 TAGE，周期 T,N,N 在真实硬件上可能几乎全中）。真实差距是 **Ir（+36%）+ IPC**。
下轮判据应以 Ir 为主、墙钟为准，不要再以 Bcm 归因。

## 3. 三个已实测方向（全部判负，但给出了边界）

### 3.1 热块下沉（把 `if` then 块挪出热循环）— asm 级 **−2.2% 墙钟**，但不能静态判定

手工改同一份 asm：`ja .Lf1_b6`（66.5% taken，跳过 88B then 块）→ 反转成 `jbe`，then 块整体移到函数尾部
（`jmp` 回汇合块）。输出一致（1742000）。

- 墙钟（taskset 绑核 15 轮 min）：52.2 → 51.1 ms（**−2.2%**，两次独立测量 −1.8%/−2.2%）。
- Ir 410.14M → 411.88M（**+0.42%**，then 块冷路径多一条 taken jmp）；cachegrind 模拟误预测 3.83M → 3.59M。
- **为什么编译器做不到**：现有匹配（`layout.cpp`）权 = 源块频率，`branch_probs` 对 `if t%3==0` 猜
  then 边 0.6（真值 0.33）。尝试修 `path_probs` 的汇合块频率（`prob = Σ 进边`，两路前驱块只抬不降）
  后，汇合块 0.34→0.85（freq 8500 > then 5100），但匹配的目标是「省掉的 jmp 权重」：汇合块只能给一个
  前驱当 fall-through，另一路（then 块自己的 `jmp`）权重 5100 仍大于热分支方向的收益差，Kuhn 增广把
  热边换回去 —— **静态模型无法区分**（动态 taken 数 3.47M vs 3.40M，几乎持平；墙钟收益来自
  前端/DSB 的「热路径无 taken 分支」，不是 taken 数）。该改动已回退，不作为默认开交付。

### 3.2 按 3 残类拆分/展开外层循环（消除 `t%3` 分支）— **判负 3.1×**

手写等价源码：`while t < steps:` 每轮喂 3 个 t，第 1 份带 append、第 2/3 份不带（= 模 3 拆分器产物）。
结果 Ir 等效、墙钟 **162 ms（+211%）**：3 份循环体让 append/tuple 内联与寄存器分配退化（体量与调用点
三倍、槽溢出）。**任何以「3× 体复制」换分支消除的方案都不可行**；若要做，必须先在克隆体上保持内联
与 RA 质量，或只复制小分支而不是整个循环体。

### 3.3 内层循环 `store.slot s8 / load.slot s8` 直通 — **−1% 量级（噪声带内）**

`%43 = index.get.unchecked` 之后 IR 是 `store.slot s8, %43; %46 = load.slot s8`，发射器发 `mov %rax,112(%rsp)`
+ `mov 112(%rsp),%rdi`（后者因为 use 点是 `index.get` 基址，寄存器别名失败、内存别名不可用）。
改 asm 直通后 min 52.7ms（基线同窗 53.3ms），**在噪声内**；但它是**纯 Ir 收益候选**：2 条 × 6.6M = 13.2M
（−3.2% Ir），且同款直通在 `fwd-temp` 里已有机制（`gen_load_slot` 别名失败时的补充规则）。

## 4. 下轮可直接落地的 Ir 缺口（按单位收益排序）

1. **`t%3` 判定的两个 10B `movabs` 常量每轮重发**（`$0xAAAA…AB` / `$0x5555…55`）：循环不变量，
   提到循环外寄存器可省 2 条/轮 = **10.4M Ir（−2.5%）**，热循环体少 20B。通用做法：循环内多次使用的
   立即数常量在 RA 阶段钉一个寄存器（需 2 个空闲 GPR；退路是只钉 1 个）。
2. **`pa_rc_dec_heap_slice_fast` 每元组 39 Ir**（68.0M，16.6%）：ITUPLE 快路径前面仍先做
   `rc==IMMORTAL / rc>1 / rc<=0` 三次检查再 16 位 kind/marked 比较；1.74M 次释放。可做「rc==1 且
   kind/marked 命中」的两字段合并快速判定（rc 低 32 位 + kind/marked 一次比较不可行，但可先比 rc==1）。
3. **ITUPLE 元组的 `rc_index` 登记不撤销**（R24 §8 既有口径，queue_sim 1.74M 次释放可再省）：
   与 R24「untracked 释放配对撤销登记」同款修法。
4. **`pa_list_self_suffix` 每次 59.6 Ir**（988k 次）：丢前缀 1–2 个元组、keep=1 的最常见形态可再
   收紧一次入口判定（`pa_rc_fast_mode_ok` + 区间合法性 + keep 分支的固定成本）。

## 5. 本轮未验证/风险

- 未构建编译器：所有编译器侧实验都用「同一份 asm 手工改写 + `as` + `cc` 链接」做 A/B；
  曾为验证布局改动自建私有构建目录 `p33-qsim6/build/priv`（不碰 build/lead），已回退源码改动。
- 墙钟窗 loadavg 13–17（并行子代理），相对值可信、绝对值偏高；pin-min 结论以 lead 统一窗口为准。
- cachegrind 分支模型不是硬件 TAGE：T,N,N 周期分支的真实误预测数可能远低于 1.45M，
  本文件的 Bcm 只用于**相对排序**，不作为墙钟归因。