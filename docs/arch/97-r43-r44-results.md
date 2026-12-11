# 97 — R43–R44 结果：selfhost 全量拆分（29 段全部 ≤1200 行）+ stage2 fixed-point 进闸门 + 优化器移植 spike + 语料缺口分类（2026-12-11）

> 五轨：① **selfhost 全量拆分**——31 个文件、29 段全部 ≤1200 行（最大 1176），`tools/selfhost_manifest.py` 成为拼接顺序唯一来源；stage2 fixed-point 不破。② **stage2 fixed-point 纳入闸门**——`checkall --fixedpoint`（冷 94–100s、缓存 0.8s）+ T4-FIXPOINT/T5 强制新鲜全量等价。③ **优化器移植 spike**——pa 侧 `opt_fold.py`（常量折叠+DCE）端到端，IR 指令 −3.79%/asm −1.05%，量出单 pass 工时 → 30 pass 估 58–110 agent-h（14–22 轮）。④ **语料缺口分类**——739 文件 27 桶（accepted 38/699 rejected），首批 B03+B04（220 首错网关组）。⑤ fannkuch/collatz vs C++ 归因（结构/算法级，负结论）。

## 0. 闸门

- **T5（--merge --full）全绿**：full 全套 + net + 自举 5 项 + **stage2 fixed-point（强制新鲜+全量等价）** + pin/realistic；fixedpoint 单项 **100.29s PASS**（P1==P2、stage2==stage3、行为等价 40/48）。
- stage1 **6/6 ACCEPT**；canonical **335/335**（359,790 行 asm）；check_size（现在含 selfhost 1200 硬限）通过。

## 1. selfhost 全量拆分（≤1200 行硬限）

- **规则落地**：`tests/check_size.sh` 扫描范围扩展到 `selfhost/*.py`（与 src/ 同 1200 行硬限，ALLOW_FILES 只减不增）；当前最大 1176 行。
- **拆分结果**：11 个超限文件按原行序纯文本切片为 29 段（parser 3 / desugar 2 / typecheck 5 / asm 8 / lower 8 / pa_compiler 3；lexer 1001、frontend 26 不变），selfhost 共 31 文件 27,404 行。
- **单一拼接来源**：新增 `tools/selfhost_manifest.py`（显式分组顺序 parser→asm→lower→opt→pc，禁 glob）；17 处 harness/bootstrap/工具入口同步，不再各自维护 cat 列表。
- **等价性与不破不动点**：`selfhost_split_check` 6 组逐字节 EQUAL；canonical 335/335；stage1 6/6；L5 全口径 tokens/ast/check 739/739/739 + IR/asm 335/335；**stage2 fixed-point P1==P2（2,006,187 行）+ stage2==stage3 二进制相同**；e2e 36/36+25、io 10/10、ast 734/734、check 872/872。
- 注：段头注释使自编译源码行号整体偏移 → P1/P2 asm sha 与二进制大小跨轮变化，但 fixed-point 性质不变（R42: 10,731,152B → R43: 10,731,176B）。

## 2. stage2 fixed-point 进闸门（stage2ci）

- `bootstrap_fixedpoint2.sh --fixedpoint`：自动生成 L5（按 selfhost 源码 sha 指纹缓存）→ P1==P2 + stage2==stage3 + 行为等价（stage2 vs stage1 编译 e2e/基准，比 stdout+rc）。
- `checkall.sh`：T4 新增 **T4-FIXPOINT**（selfhost 编译器源码/`selfhost_splice.py`/bfp2 改动触发）；T5 强制新鲜+全量等价；独立模式 `--fixedpoint` 一条命令复现。
- 实测：真冷 **94.56s**、仅结论未命中 **81.7–86.4s**、同指纹缓存 **0.76–0.83s**；T5 口径 `--no-cache --full-equiv` 101.5s（40 equal / 8 skip_s1——pa 自举编译器只覆盖 12 基准中可编译的 4 个，其余显式 skip 不掩盖）。失败路径全部实测 exit 1（P1/P2 首差行/hunks/diff.patch、binary mismatch、behavior mismatch、not-ready 首错）。
- **成本明确**：自举编译器源码改动的合并每次冷跑 ~82–100s（缓存同指纹 0.8s）。

## 3. 优化器移植 spike（optspike）

- `selfhost/opt_fold.py`（440 行 pa）：C++ `opt/fold.cpp`+`opt.cpp fold_all` 最小移植——int 常量折叠（bin.add/sub/mul/and/or/xor、un.neg/bitnot）、常量 branch→jump、use-count DCE；与 C++ 差异逐条注释（float/cmp/convert 未做、纯白名单收窄）。
- 接入：manifest 新增 `opt` 组（排在 pc 前），`pa_compiler --opt=fold` 显式 opt-in（默认关、关时产物不变）；验证 harness `tools/selfhost_optspike.py`（18.6s）。
- 数据：IR 总行 52,583→51,013（−2.99%）、指令行 41,416→39,846（**−3.79%**）；asm 359,790→356,000（−1.05%）；零回归 335/335；`--opt=fold` 下 canonical 335/335 + tests/run accepted 38/38 stdout+rc 一致；pa 输出与独立 Python 参考实现 335/335 逐字节；二次应用 0/335（固定点）。
- **工时量化（核心产出）**：单 pass 端到端 ≈**15–20 min**（选型/原型/移植/集成/调试/验证）→ 30 pass 估 **58–110 agent-h（中位 ~85）→ 14–22 轮**（4–5 路并行 + 框架先行 1–2 轮 + 集成/性能 3–5 轮）；**lead 的 15–25 轮估成立但偏乐观端**；若要求 12 基准性能对齐再 +5–10 轮，若 opt 下重验 stage2 +2–3 轮。
- 关键教训：tier C/D pass 必须结构化 IR 框架（一次性 6–10h），文本层只够 tier A/B；`index.set/field.set` 的 `" = "` 非 def 是文本 use 计数陷阱。**负结论：fold+DCE 仅 asm −1.05%，预期墙钟 <1%——不是性能杠杆**；优化器价值在 inline/LICM/BCE/去虚拟化，应按基准命中排序而非 30 pass 平摊。

## 4. 语料缺口分类（corpus1）

- `tools/selfhost_corpus_gaps.py`：739 文件逐文件扫描（1.4s/全量）→ **accepted 38、rejected 699、stage0_skip 2**；**27 桶、未归因 0**；construct 机械核对 522/526（99.2%）；repro 24/24。
- top 桶：**B04 import 模块 179**（XL）、**B02 注解形态 107**（L）、**B03 from-import 41**（M）、B15 容器类型面 37、B01 49、B06 31、B05 26、B16 25、B17 print 18、B14 str/bytes 方法 17。
- 跨桶掩蔽：B02 的 107 例中 B13×62、B15×51、B14×43；B04 的 179 例中 B14×78、B12×73、B15×50。
- **首批建议（按网关/掩蔽而非分数）**：**B03+B04**（220 首错，同一张 stdlib 模块/成员表）→ **B02+B01**（156，unknown/推断域）→ **B15+B14**（54）。单门乐观上界 38→365→420→451（仅排序用，须每阶段复测 accepted+IR 逐字节）。
- 负结论：只补 annotation/import 会把首错后移而非 accepted；B21 C 互操作 26 + B26 语言扩展 3 建议 out of scope（纯 Python 分母 708）；accepted 中 5 例 IR 不逐字节、2 例 asm 不逐字节是正确性 bug 面，应先于扩语料。

## 5. fannkuch / collatz vs C++ 归因（cpp2，负结论）

- 启动开销修正后算法段：fannkuch pa 3.10ms vs C++ 2.03ms = **1.53×**；collatz 11.20 vs 10.78 = **1.04×**。
- fannkuch 结构级：`temp=[]`（20,160 次）生命周期 4.14M Ir = **25%**；C++ 多吃两项 g++ 变换（前缀移位→memmove、n=8 常量 temp 拷贝→movdqu）。诊断变体 temp 预分配仅 −5.5% → 非单点。
- collatz：g++ 把奇数步与除 2 融合（trip 减半，分支 10.24M→5.12M）；融合源码 pin pa_fused/cpp=1.025（解释约 2/3 差距）；墙钟由**误预测**主导（1.70M vs 1.56M）。
- 判定：均属算法/语义级，不属 uop 级；建议不追这两例 ≤0.95（fib 同理按算法级豁免/另轨）。

## 6. 下一步（R45）

1. **语料网关组**：B03+B04（import/from-import + stdlib 模块成员表）→ 目标 accepted 38→150+；每阶段复测 accepted + IR 逐字节。
2. **优化器框架**：结构化 IR 框架（tier C/D 前置，6–10h）+ 按基准命中排序移植（inline/LICM/BCE 优先于平摊 30 pass）。
3. **stage2 工程化收尾**：T4-FIXPOINT 冷跑 100s 成本优化（增量/缓存策略）；stage2 行为等价扩展到更多语料。
4. 自举生产化剩余门槛：语言/标准库覆盖（27 桶路线图）、优化器移植（14–22 轮）、编译器自身性能。
