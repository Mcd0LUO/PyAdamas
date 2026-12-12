# 120 — 自举替换 C++ 战役计划（2026-12-12）

> 决定：**fib 不做语义变换**（保持 RecursionError 语义，接受 1.32；选项 B 归档）。
> 目标：**全面并行推进「用 pa 自举编译器替换 C++ 生产编译器」**。C++ 仅保留为 bootstrap 种子（stage0）与对照物。

## 0. 当前差距（战役起点）

| 维度 | 现状 | 替换 C++ 所需 |
|---|---|---|
| 语言覆盖 | tests/run accepted **133/745（17.9%）**；canonical **417/417** | ≈100%（745/745 正例 + strict 负例行为一致） |
| 优化器 | pa 侧 **0 个默认 pass**（opt_fold/licm/bce/ilv/inline/tailr1 全 opt-in；pa 产物 = -O0） | pa 侧 -O2 流水线（≈30 pass）产物与 stage0 -O2 **逐字节相同** |
| 自举不动点 | -O0 canonical fixed-point（P1==P2）已达成 | **-O2 fixed-point**（stage0 -O2 编 pa 源 → P1；P1 编 pa 源 -O2 → P2；P1==P2） |
| 编译器自身形态 | 自举产物是 -O0 编译器（慢） | 生产二进制 = stage0 -O2 编译 pa 源（hybrid bootstrap）→ 编译速度可接受 |
| 工程化 | 无模块缓存/诊断 parity/发布布局切换 | 缓存、诊断、开关、CI 切换 |

## 1. 里程碑（可验收）

| 里程碑 | 判据 | 预估轮次 |
|---|---|---|
| **M1 覆盖 100%** | tests/run accepted 745/745（IR/asm 与 stage0 -O0 逐字节）；strict 负例首错/拒绝面一致 | 15–25 轮（8 桶并行） |
| **M2 pa -O2 管线** | pa -O2 产物与 stage0 -O2 逐字节一致（canonical 全量 + 12 基准）；性能 ≥ C++ 路径 | 12–20 轮（pass 移植 + 管线/框架） |
| **M3 -O2 自举不动点** | stage0 -O2 编 pa 源 → P1；P1 以 -O2 编 pa 源 → P2；**P1==P2 逐字节** + stage2==stage3 二进制相同 | 3–5 轮（接管 M2 后） |
| **M4 切换生产** | 默认使用自举二进制；12 基准性能与基线一致（不退化）；stage0 仅作种子；回归闸门 | 3–5 轮 |

## 2. 并行轨（每轨独立 worktree/代理）

| 轨 | 内容 | 依赖 |
|---|---|---|
| **T-OPT** | pa -O2 管线：框架（pass 驱动/调试/验证）→ 按 C++ pass 顺序移植（inline/self_unroll/fold/licm/bce/ilv/shift/parity/…）→ 逐 pass oracle 逐字节 → 全管线对拍 | M2 主线 |
| **T-COV-1** | B05 类继承（26）+ B06 类体特性（31） | 无 |
| **T-COV-2** | B07 async/await（24）+ B09 嵌套函数/闭包（12） | 无 |
| **T-COV-3** | B01 unknown/推断（55）+ B16/B17 迭代/print 面（25+18） | 无 |
| **T-COV-4** | B04 剩余（模块类余项/csv/io）、B13/B18 等杂项 | 无 |
| **T-PROD** | 生产二进制管线：stage0 -O2 编 pa 源（L5）→ 自举二进制；编译速度/行为/缓存；M3/M4 工程化 | M2 就绪后 |
| **T-SPEED** | 编译器自身速度（自举二进制 -O2 vs C++ -O2 编译用户程序吞吐）+ C++ 构建速度维持 | 无 |

## 3. 验证纪律（所有轨）

- 语言轨：accepted 与 IR 逐字节**双数字**；canonical 旧例零回归；stage1 6/6；stage2 fixed-point；check_size。
- 优化轨：**逐 pass C++ 单 pass oracle 逐字节**（LICM/ILV/BCE 已固化手法）；全管线需 stage0 -O2 全量对拍。
- 生产轨：M2 判据达成前不切换默认；切换需 12 基准不退化 + 全闸门。
