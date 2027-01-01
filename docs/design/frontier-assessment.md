# 前沿编译器评估（2027-01-01）

> 口径：基于 2026-12-31 的仓库状态（`HEAD=8aecaa18`，工作树另有未提交改动）做的一次快速评估：静态浏览 `src/`、`runtime/`、`stdlib/`、`docs/`，实跑 README 示例一次，未重跑 gate。性能数字引用 `bench/compare/RESULTS-release.md`（2026-11-16 快照），仅作量级参考。

## 结论

PyAdamas 的强项不在“优化 pass 多”，而在**自举完整性 + 正确性工程纪律**：用自己写的编译器编译自己、O0/O2 双档 + CPython oracle 差分、固定点自举、20 分区审计与逐条处置。这套实践在个人编译器项目里很少见，也是往“前沿”走时最值钱的底座。

短板是**语义层没有前沿特性、优化器仍是手写固定管线、工具链不是平台**。不建议全面追 MLIR 化或依赖类型，集中押三个点即可。

## 能力地图

| 层 | 前沿特征 | 代表 | PyAdamas 现状 |
|---|---|---|---|
| 语义与类型 | 效应系统（algebraic effects & handlers）、精化类型 + SMT、依赖类型、所有权/借用 | Koka、OCaml 5、Liquid Haskell、Dafny、Rust | 有 HM 风格推断 + 流敏感窄化 + `Optional` 窄化；无 effects、无精化类型、无所有权 |
| IR 与优化 | e-graph 等式饱和、多级 IR（MLIR dialect）、polyhedral 循环优化、自动向量化 | MLIR、Cranelift egraphs、TVM/TileLang | 32 个手写 pass（SCCP/GVN/LICM/inline/escape 等），固定管线；无 e-graph、无 memory SSA、无 polyhedral |
| 执行模型 | 分层 JIT + 投机优化 + 反优化、PGO/BOLT、LTO | V8、Graal、PyPy | 纯 AOT；已有 PGO、LTO（`docs/design/pgo.md`、`lto.md`）；无 JIT |
| 正确性工程 | 翻译验证、验证编译器、随机程序差分 fuzz | CompCert、CakeML、Alive2、Csmith/EMI | 已有 CPython oracle 差分、O0/O2 双档对拍、审计制度；缺 pass 级机器验证与自动 fuzz |
| 数值 / AI 编译 | 张量 dialect、算子融合、tiling/layout、自动微分、GPU offload | torch.compile、Triton、JAX、Enzyme | pya-dogfood 有纯 PyAdamas 的 NumPy 子集；编译器侧无数组 dialect、无融合、无自动微分 |
| 工具链 | 查询式增量编译、LSP、错误恢复诊断、DWARF/可复现构建 | salsa / rust-analyzer | 有 `--json` 诊断、模块缓存、内容寻址的包管理（`pyadamas.toml`/`lock`）；`pya-lsp` 明确排在最后 |

## 差距（按影响排序）

1. **正确性证据是人工的**：审计靠人读代码 + 少量复现，修完的批次还没有新的 gate 报告背书（`gate-merge.json` 仍是 2026-12-26 的旧报告，与当前二进制不符）。
2. **数值负载差距**：对 Go/C++（11-16 快照），binary_trees/fasta/fib/mandelbrot 与 Go 打平，但 matmul（15.6 ms vs Go 2.6 / C++ 2.0）、nbody、spectral_norm 慢 3–6 倍——瓶颈不在后端指令选择，而在缺少数组层优化。
3. **优化器不可搜索**：pass 顺序和触发条件写死，新 pass 的边际收益递减。
4. **语言层没有“别人没有的东西”**：Python 风格语法 + 静态类型是卖点，但不是前沿特性；`async/await`、generator、`with`、异常各自为政，没有统一的效果模型。
5. **迁移中途的交付面**：runtime 自举迁移进行中（提交 `d3853168` 退役 65 个 `rt_*.c` 为 47 个自托管模块，当前 `runtime/selfhost/*_mod.py` / `RUNTIME_MODULES` 为 51 个），Win64 完整运行时产线（`pyadamas_rt_win64`）已恢复，但仍需补齐跨平台完整 gate 证据。

## 建议下注（按投入产出比）

1. **把正确性变成机器门禁**：对优化 pass 做翻译验证（SMT 证 peephole 等价）或随机程序差分 fuzz（对拍 O0/O2/CPython 三份语义）。现有 oracle 与双档基础设施可直接复用，边际成本最低、护城河最深。
2. **效应系统**：把 async/await、generator、`with`、异常统一为 effects/handlers。Python 语法阵营尚无人做，且与现有 vthread / async 运行时天然衔接，是语言层最可能的差异化前沿点。
3. **数组 / 数值编译**：为 pya-dogfood 的 ndarray 做数组 dialect + 循环融合 + 自动微分，直接兑现 matmul/nbody 的性能短板，同时踩中 2026 最热的编译赛道。

**不建议追**：再手写 10 个 pass（不如上 e-graph）；MLIR 化基础设施（单命名空间自研管线的边际收益低）；依赖类型（投入产出比差）。分层 JIT 高风险高回报，可作可选项，先把 AOT + PGO 做扎实更划算。
