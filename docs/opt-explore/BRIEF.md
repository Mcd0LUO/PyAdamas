# PyAdamas 深度优化探索 · 20 路分区任务书（BRIEF）

> 本文件由 Organizer 撰写，所有分区代理先读本文件再动手。报告模板、约束、环境路径都在这里。

## 0. 这次要回答的两个问题

1. **差距在哪**：ultra-bench 39 项（Go / C++ / PyAdamas 三语同题）总分 C++ 87.91、Go 68.49、PyAdamas 22.84；PyAdamas 的 A 数值 13.4、B 文本 10.3、D 并发 22.4、G 算法 24.2、H 管线 21.4（C++=100）。这些 3–70 倍的差距，根因具体落在**哪一层、哪个 pass、哪个运行时函数、哪种值表示/内存布局**？
2. **能借什么**：业界（CPython 3.13/3.14、V8、PyPy、Graal/Truffle、Go runtime、Rust/LLVM、Swift、LuaJIT、Julia、Cranelift、MLIR、mimalloc/jemalloc、hashbrown/SwissTable、io_uring/IOCP、Perceus/FBIP 等）已经验证过的哪些**现代模式**可以借到 PyAdamas——注意 PyAdamas 的既定设计是**纯 AOT**：产出独立原生程序，**不引入 JIT、不做运行时重编译、不回退解释器**（见 `docs/design/roadmap.md`）。与这条冲突的模式，要写成"在 AOT 约束下的等价形态"（例如离线 PGO 驱动的特化、带守卫的类型特化快速路径、AOT 内联缓存等）。

## 1. 环境与快照

- 仓库：`D:\code\py\PyAdamas`，git HEAD `da93b959`（"Skip low non-pointers in gc_mark and vtable slot in instance scan"）。
- **工作树含未提交改动**（另有会话在动，属正常）：`bootstrap/runtime_selfhost*.{py,c}`、`runtime/rt_rc.c`、`runtime/selfhost/{any_num_cmp_mod,dict_mod,list_core_mod,list_mod,sort_mod,str_methods_mod,str_numconv_mod}.py`、`runtime/selfhost/rt_abi.cpya`、`src/backend/{func,mod,nn,o2_append,o2_fpwin,o2_idx_tail,parse_meta}.py`、`src/lower/builtin2.py`、`docs/index.md`，另有未跟踪 `bench/composite/`、`docs/design/generalization-dependencies.md`。**以磁盘内容为准**；结论若依赖这些文件，注明"工作树快照，含未提交改动"。
- 编译器本体（可直接用，不要重建）：`D:\code\py\PyAdamas\build\win\pyadamas.exe`（2027-01-01 23:05 构建）。
  - 用法：`$env:PYADAMAS_STDLIB_DIR='D:\code\py\PyAdamas\stdlib'; & 'D:\code\py\PyAdamas\build\win\pyadamas.exe' build -O2 -o <你的目录>\x.exe <你的源.py>`；也有 `asm`、`check`、`run` 子命令（`pyadamas.exe --help`）。
- 基准工程：`D:\code\py\ultra-bench`
  - 报告：`build\ultra-result.md`（2027-01-02 00:26 生成；Win11 32 逻辑核；warmup1+timed5 轮；单线程用例绑 P 核 CPU4；min 口径）。
  - PyAdamas lane 源码：`pya\main.py`（39 用例，含 `buffer(...)` 等 PyAdamas 特有写法）；对照实现 `go\*.go`、`cpp\*.cpp`。
- 设计文档（先读你分区相关的那份，多半已写明已知限制）：`docs\design\{roadmap,architecture,compiler-structure,runtime,gc,vthread,mn-concurrency,net,pgo,lto,static-boundary,generalization-dependencies}.md`；`docs\reference\{dynamic-representation,container-boundary,language,compatibility}.md`；`docs\development\testing.md`。
- 历史审计：已经做过两轮 20 路**正确性**审计（报告在 git 历史里，工作树已删：`git show HEAD:docs/audit/round-2/00-summary.md`）。**不要重复正确性审计**；但如果某条性能方案会踩到已知语义约束（如容器边界、RC 销毁顺序、异常/取消），要引用它。

### 1.1 基准明细（ms，min 轮；分数 = 最快 min / 本语言 min × 100）

| 用例 | 名称 | Go | C++ | PyAdamas | PyAdamas 分 |
|---|---|---:|---:|---:|---:|
| A1 | int_mix | 246.3 | 263.6 | 269.9 | 91.3 |
| A2 | fp_sum | 195.3 | 102.2 | 797.1 | 12.8 |
| A3 | mandelbrot | 335.6 | 340.7 | 759.5 | 44.2 |
| A5 | matmul_naive | 262.6 | 138.4 | 9133.0 | 1.5 |
| A7 | fft | 390.3 | 385.5 | 6185.3 | 6.2 |
| A8 | sieve | 267.9 | 290.5 | 2258.3 | 11.9 |
| B1 | str_build | 278.0 | 155.9 | 591.5 | 26.4 |
| B2 | wordfreq | 240.6 | 458.4 | 2651.6 | 9.1 |
| B4 | csv_sum | 225.0 | 184.4 | 1599.5 | 11.5 |
| B5 | json_parse | 245.0 | 148.2 | 2179.0 | 6.8 |
| B8 | utf8_scan | 223.5 | 166.3 | 2182.2 | 7.6 |
| B10 | num_roundtrip | 226.9 | 101.0 | 1170.7 | 8.6 |
| C1 | mem_copy | 385.6 | 320.6 | 781.2 | 41.0 |
| C3 | alloc_churn | 883.9 | 738.4 | 2095.2 | 35.2 |
| C4 | ptr_chase | 618.7 | 603.9 | 550.0 | 100.0 |
| C5 | slice_grow | 307.4 | 187.9 | 245.9 | 76.4 |
| C6 | hashmap_mem | 367.3 | 364.0 | 1578.2 | 23.1 |
| D1 | par_sum | 470.3 | 253.2 | 4393.8 | 5.8 |
| D4 | chan_pipe | 644.2 | 106.3 | 1217.9 | 8.7 |
| D5 | ping_pong | 879.9 | 344.1 | 511.2 | 67.3 |
| D6 | atomic_inc | 633.3 | 542.0 | 112.7 | 100.0 |
| D9 | worker_pool | 404.4 | 1117.7 | 2440.6 | 16.6 |
| E1 | tcp_pingpong | 383.4 | 542.7 | 716.5 | 53.5 |
| E2 | tcp_stream | 548.5 | 529.7 | 726.4 | 72.9 |
| E3 | tcp_conns | 937.0 | 961.3 | 7163.7 | 13.1 |
| E4 | http_get | 778.5 | 439.8 | 441.5 | 99.6 |
| F1 | file_write | 240.5 | 203.2 | 205.2 | 99.0 |
| F2 | file_read | 134.2 | 130.6 | 556.2 | 23.5 |
| F3 | line_scan | 541.1 | 838.3 | 1924.1 | 28.1 |
| F4 | random_read | 408.0 | 330.3 | 369.8 | 89.3 |
| G1 | sort_ints | 582.1 | 482.0 | 994.0 | 48.5 |
| G2 | sort_recs | 252.4 | 162.2 | 196.2 | 82.7 |
| G3 | hashmap_int | 420.6 | 416.4 | 1536.8 | 27.1 |
| G5 | heap_pq | 444.1 | 183.2 | 502.4 | 36.5 |
| G7 | bfs_graph | 250.8 | 174.4 | 1686.0 | 10.3 |
| G13 | game_of_life | 601.1 | 387.0 | 7901.5 | 4.9 |
| H1 | composite_core | 153.7 | 114.6 | 87.1 | 100.0 |
| H2 | wordcount_pipeline | 149.3 | 107.1 | 1930.1 | 5.5 |
| H3 | jsonl_pipeline | 197.6 | 309.9 | 1111.0 | 17.8 |

分类得分（几何均值，最快=100）：A 13.4 / B 10.3 / C 48.0 / D 22.4 / E 47.5 / F 49.2 / G 24.2 / H 21.4。权重 A20 B15 C15 D15 E10 F5 G15 H5。

### 1.2 代码地图（只列分区会用到的）

- `src\frontend\`：lexer / parser / atom / desugar / class_desugar / desugar_dataclass（约 20 文件）
- `src\typecheck\`：decl / expr / stmt / methods / main / typecheck
- `src\ir\`：model / analysis / calls / copies / flow / frontier / memoryssa / optmeta / ownership / phi_simplify / rc_verify / replace / scalar / verify
- `src\lower\`（约 90 文件，静态特化降级）：base / expr / op / op_method / call / call_a/b/c、call2、call_gen / builtin2、builtin2_a、builtin3 / stmt / stmt_a / for_cls / comp / gen / generator_frames / coro / async_ops / async_calls / vthread / native*, natcls / closure / methodargs / container_inference / infer / promote / borrow / ownership / sets / listsuffix / sequence_ops / cimport / pymod* / raises / exc / with_stmt / match / print_call
- `src\opt\`（O2 32 个 pass，O3 33 个；`registry.py` 管注册与开关）：and_chain / arg / bce / cse / dict / dse / escape / escape_local / exc / fold / fwd / gpromote / gvn / ifconv / ilv / inline / jump / licm / lptr / parity / pipe / rc / rotate / sccp / selfun / unroll / vbounds
- `src\backend\`：asm.py（x86-64 汇编发射与编码）/ abi.py / machine.py / machine_abi.py / machine_frame.py / machine_schedule.py / nn.py（窄化/数值？自行确认）/ data.py / emit.py / emit_alu.py / emit_fixed.py / func.py / function_body.py / mod.py / analysis.py / sort.py / win64.py / aarch64.py / parse.py / parse_meta.py；O2 与优化后端：o2.py / o2a.py（有界迭代掩码批处理 SIMD）/ o2_append.py / o2_devirt.py / o2_fpslot.py / o2_fpwin.py / o2_idx.py / o2_idx_tail.py / o2_layout.py / o2_pin.py / o2_ra.py / o2_ra2.py / o2_vec.py / o2_vec2.py / o2_vec3.py / **pgo.py**（离线 PGO，影响块布局）/ aarch64.py
- `src\driver\`：cli / compiler / native / lto（跨模块 LTO，替换严格证明的整数叶调用）/ irfast / pkg* / win / diagnostics
- `runtime\`（C 运行时）：rt_gc.c(41K) / rt_rc.c(20K) / rt_vthread.c(71K) / rt_net.c(57K) / rt_net_win.c / rt_subprocess*.c / rt_eh.c / rt_personality.c / rt_cffi.c / rt_*.h（rt_api_containers.h / rt_api_memory.h / rt_api_text.h / rt_api_values.h / rt_api_layout.h / rt_api_concurrency.h / rt_api_stdlib.h …）
- `runtime\selfhost\*.py`（用 PyAdamas 自己写的运行时/标准库实现，编译进 rt；dict_mod、list_mod、list_core_mod、sort_mod、str_methods_mod、str_numconv_mod、any_num_cmp_mod、rt_abi.cpya 等）；`runtime\win_min\`、`runtime\win_shim\`、`runtime\arm64\`
- `stdlib\*.py`（约 60 模块：heapq、csv、json?（未列出，可能在 selfhost 或 src/lower/json_calls）、functools、itertools、collections?…自行确认）
- 生成代码的编译入口：`build\win\pyadamas.exe build -O2|--opt=pipe3 ...`

## 2. 硬约束（违反即作废）

1. **只读源码**：不得修改 `src\`、`runtime\`、`stdlib\`、`bootstrap\`、`tests\`、`build\`、`CMakeLists.txt`、任何 git 跟踪文件。
2. **不重建、不重跑整套基准**：不运行 cmake / bootstrap / gate / `pyadamas.exe` 编译自身 / 全套 ultra-bench / release。20 个代理同机并发，重活会把机器打爆。
3. **允许**：用现有 `build\win\pyadamas.exe` 编译**几十行**的小实验到自己的 `docs\opt-explore\scripts\<NN>\` 目录并运行（单次 < 2 s）；用 `asm` 子命令看生成汇编；读 git 历史（`git show` / `git log`）；用本机 CPython 3.13/3.14 做参照；用 web 搜索查资料。
4. **只写自己的文件**：报告 `docs\opt-explore\<NN>-<slug>.md`（NN 两位数字）；脚本与临时产物 `docs\opt-explore\scripts\<NN>\`。**不要写 `00-summary.md`**（Organizer 汇总用），不要碰别人的编号文件。
5. 计时结论只在差异 ≥ 2 倍时才下断言；1.5 倍以内写"噪声内，未定论"。所有实测都要在报告里写出命令和样本规模。
6. 报告正文 8–15 KB，中文；引用代码用 `相对路径:行号`（如 `src/opt/registry.py:120`）；外部来源给真实 URL。

## 3. 报告模板（必须照此结构，Organizer 按这个抽取）

```markdown
# NN · <标题>

## 0. 汇总卡片
- 一句话根因：
- 最大单点收益（用例 当前ms→目标ms，方案，难度 S/M/L）：
- 可借鉴现代模式（≤4 个：模式名(代表系统)）：
- 建议优先级（P0/P1/P2 各列 1–3 条）：

## 1. 结论摘要
（3–5 条，每条一句结论 + 证据/数字）

## 2. 现状与证据
（file:line；基准数字；自己的小实验及命令；设计文档里已写明的限制）

## 3. 根因
（按影响排序；给数量级或占比估计并标注"估算"）

## 4. 可借鉴的现代模式
（每条：**模式名** / 代表系统或论文 / 机制 2–4 句 / 来源 URL / 映射到 PyAdamas 的落点）

## 5. 落地方案
（每条：方案名 · 改哪些文件/函数 · 难度 S/M/L · 风险与语义约束 · 预期收益（用例→目标 ms，倍数）· 依赖/前置）

## 6. 验证与度量
（怎么测；用哪些现有测试/基准；验收指标；防回归点）

## 7. 优先级建议
（P0/P1/P2 列表，按 收益×置信度/成本 排序；标出"最小可行第一步"）
```

## 4. 质量红线

- 数字三选一：来自 `ultra-result.md`、来自你自己写明命令的小实验、或明确标注"估算"。不得编造。
- 外部来源必须真实可查（PEP、官方文档、论文、公开源码仓库），给 URL；拿不准就不写。
- 不写"重写后端/换 LLVM"这种空泛建议；每条方案落到本仓库的文件/函数级。
- 尊重既有设计决策（纯 AOT、无 JIT、语义优先、每条优化可独立回退、O2 默认 32 pass）；与决策冲突的模式写成 AOT 等价形态。
- 若发现某条 ultra-bench 差距其实是**基准写法/语言缺位**导致的（例如 PyAdamas 缺 typed array、缺 radix sort、缺 `bytearray` 等），要如实写出并给出语言/标准库层的补齐方案。
