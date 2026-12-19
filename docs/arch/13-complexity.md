# 编译时间复杂度与热点（C 组评审）

> 评审对象：`/src/luo-proj/pyadamas`，C++23 编译器（syntax→typecheck→lower→IR→opt→x86-64 asm）+ C11 运行期。
> 窗口：2026-12-08 21:04–21:45（Asia/Shanghai）。
> **版本注记（重要）**：任务开始时 HEAD=5307291d、`build/lead/pyadamas`=0.952（21:01 构建）；评审期间 HEAD 实际推进到 6f975ff8 → d6551f05，且 **build/lead 在 21:20 被重建**（BuildID 7d3acfc1→74ce46ce，313 MB，仍称 0.952、未同步 HEAD）。
> 因此跨窗口绝对毫秒不可比（多租户 load 20–40 波动），本文只用同窗口相对值/比值；关键项在 21:20 后二进制复测过。命令见附录 A。全程未改仓库代码、未跑套件/difftest。

---

## 0. TL;DR

### 0.1 评分卡（1–5，仅本组主题）

| 维度 | 分数 | 一句话依据 |
|---|---|---|
| 渐进复杂度（各阶段 T(n)） | **2** | 词法/语法/降级/代码生成基本线性；但 opt 有 3 个按基本块数的 O(nb²)~O(nb³) pass，单函数 5121 块时 opt 从 84 ms 涨到 2226 ms（n 4×、时间 26×）。 |
| 最坏输入鲁棒性 | **3** | 深层表达式嵌套有显式深度上限（200/800，抛错不爆栈）；但“单函数多分支”没有上限/预算，实测 5121 块 2.5 s。 |
| 固定成本 / 常数 | **1** | 每次 `build` 都 FNV 哈希自己的 **313 MB** 带 `-g` 二进制（+1.6 MB rt.o）：实测 **166 ms**，占单文件 build 的 73%、占全缓存命中路径的 **97%**（4.3 → 161 ms，37×）。 |
| 外部工具成本（as/ld） | **2** | 259 文件语料：编译器 4483 ms，`as` **3023 ms（40%）**；单文件 build 的 `ld` 固定 ~49 ms（rt.o 有 2407 个 section）。 |
| 增量 / 缓存有效性 | **4** | 缓存设计与键正确性（0.951 把 22 个 codegen 开关折进 toolchain 指纹）是本次评审最扎实部分；命中路径本体 4.3 ms，被 C1 拖到 161 ms。 |
| 并行 / 吞吐扩展 | **2** | 多模块编译完全串行（`driver/build.cpp:873` 一个 for；src 无 `std::thread`）；128 模块 --rebuild 622 ms。 |
| 复杂度治理（防回归） | **1** | 无 T(n) 或“大函数”压力门禁；`perf` 因 `perf_event_paranoid=4` 不可用；234_re_opt 是唯一大函数样本，5121 块形状无人测。 |

### 0.2 三条最高杠杆建议（每条可证伪）

**L1（P0，必做）：`toolchain_id()` 从“哈希整个二进制”改成“读 ELF build-id / 构建期 stamp”。**
- 做什么：`src/driver/build_cache.cpp:100-154` 的 `file_digest("/proc/self/exe")`+`file_digest(rt.o)` 换成 O(1) 构建标识（优先 linker 已写入的 `.note.gnu.build-id`，读 64 B；无 note 回退“源码版本+构建时间 stamp”；最后才回退现哈希）。
- 收益：全缓存命中单文件 build **161 → 4.3 ms（37×）**；`--rebuild` 单文件 **227 → 62 ms（3.7×）**。
- 成本：20–40 行 + 一条 configure 规则；不碰 codegen。
- 风险：缓存键正确性（0.951 刚修过同类雷）。保留“二进制内容变→缓存失效”性质（build-id 是链接输入的函数，等价成立）。
- 怎么证明：交替 15 轮 min-of-15（隔离 cache，`--rebuild` 与命中两条路径）；“重链接但不改源码→必须 miss”测试；全语料 asm sha256 不变。

**L2（P0）：修 opt 对“单函数多基本块”的超级线性——三处候选集预过滤 + LICM 批量外提。**
- 做什么：① `rotate_one_loop`（`src/opt/loop.cpp:875`）先一次 SCC/回边扫描得候选头，无回边直接 O(nb) 返回（现在每块都做整图 DFS，外层还最多 24 轮）；② `if_convert_accumulators`（`src/opt/ifconv.cpp:110`）把每候选的 `pred_count()`（`:86`，扫全函数）换成入口预计算+增量维护；③ `version_bounds_affine_function`（`src/opt/intloop_bce.cpp:1080`；R34 前在 `intloop_bce.cpp:862`）的 `il_compute_dom`（`src/opt/intloop_bce.cpp:99`，**nb×nb char 矩阵**）换成 loop.cpp 已有 bitset 版；④ `licm_function`（`src/opt/loop.cpp:768`）把“改一个循环就 break 重算”（`:802`）+64 轮上限改成“一轮对所有候选各 hoist 一次”。
- 收益（实测外推，估算）：234_re_opt 的 `ir -O2` lower 段 **121.7 → ~20 ms（6×）**；合成 5121 块函数 opt **2226 → ~200 ms（约 10×）**；语料 opt 854 ms 中前 4 文件 245 ms，约省 20%。
- 成本：4 处局部改动，不动语义；风险在“预过滤漏掉真循环头”→ 生成 asm 变化。
- 怎么证明：callgrind Ir（big2560：rotate 31.3%+ifconv 24.9%+bce 20.1% 应降到 <5%）+ n=1280/2560/5120 曲线（当前指数 2.2–2.6 应回 1.0–1.2）+ 全语料 asm sha256。

**L3（P1）：模块级并行 + 合并 `as` 调用。**
- 做什么：`prepare_program` 的 `for (auto* u : p.order)`（`src/driver/build.cpp:873`）按模块 DAG 层并行（先 2–4 worker，独立临时目录，接口依赖保留现有 flock/原子写）；无依赖模块的 `.s` 合并成一次 `as` 调用。
- 收益（估算）：flat128 `--rebuild` **622 ms → 目标 ≤150 ms（4×）**；每模块一次 `as` 进程（~2–5 ms 启动税，128 模块 ≈ 0.3–0.6 s）。
- 成本：driver 并行框架 + 诊断顺序稳定（按模块名排序缓冲）；风险：缓存写竞态、`-j` 缺省、可复现构建。
- 怎么证明：用 `PYADAMAS_TIMING` 已有 per-unit 计时（`src/driver/build.cpp:789-800`）比较串行 sum/并行 wall；A/B 交替 + 输出逐字节一致。

---

## 1. 量化现状

### 1.1 方法

- 机器：Xeon Gold 6252（2.1 GHz，affinity 内 48 逻辑核），多租户 load 20–40。
- 计时：Python `perf_counter_ns`，`taskset -c 24`，每点 3 次取 min；语料统计 1–2 次取 min。
- 缓存隔离：`PYADAMAS_CACHE_DIR=/tmp/arch-cache`、`/tmp/arch-mcache`。
- 二进制：`build/lead/pyadamas` 0.952（21:20 重建，BuildID 74ce46ce…，313,895,080 B，含 `-g` 未 strip）。
- 内部阶段用 `PYADAMAS_TIMING`（`src/driver/build.cpp:480-800`、`src/main.cpp:585-598`）：check / lower（**含 opt**）/ asm(=generate_asm) / cc(=as)。

### 1.2 语料分阶段时间预算（O2，259 文件：tests/run 抽样 136 + 最大 25 + bench 全部 + CPython stdlib 抽样；ms，总和口径）

| 阶段 | 总时间 | 占比 | 中位/文件 | p90 | 峰值 |
|---|---:|---:|---:|---:|---|
| 进程启动（空文件基线 min≈2.0–2.2 ms） | 569.8 | 12.7% | 2.2 | — | — |
| 词法+语法+desugar（`check --syntax`） | 890.1 | 19.9% | 2.3 | 5.8 | 403_decimal.py |
| 类型检查（`check`−syntax） | 373.9 | 8.3% | 0.4 | 1.2 | 515_stdlib_a.py（重查 8 轮） |
| 降级（`ir -O0`−check） | 618.9 | 13.8% | 0.8 | 2.5 | 234_re_opt.py |
| 优化（`ir -O2`−`ir -O0`） | 854.2 | 19.1% | 0.6 | 3.5 | 234_re_opt.py 120.3 |
| 代码生成（`asm -O2`−`ir -O2`） | 1175.7 | 26.2% | 1.3 | 6.9 | 344_vect.py |
| **编译器合计** | **4482.6** | **100%** | 12.4 | — | — |
| 外部 `as`（同语料实测） | **3023.1** | **40.3%**（编译器+as=7505.7） | — | — | flat10240 单文件 2614 ms |

结论：语料级每文件编译的大头——**codegen 26% > syntax 20% > opt 19% > lower 14% > startup 13% > typecheck 8%**；把 `as` 算进来后**外部汇编器占 40%**。

### 1.3 单文件 `build` 成本栈（bench/realistic/queue_sim.py，438 行，`-O2 --rebuild`）

| 组成 | ms | 占比 | 证据 |
|---|---:|---:|---|
| `toolchain_id()` 哈希 313 MB 自身 + 1.6 MB rt.o | **166** | **73%** | A/B：227.5 ms vs `PYADAMAS_TOOLCHAIN_ID=x` 61.7 ms |
| `ld`（rt.o 2407 sections + `--gc-sections`） | ~45–50 | ~20% | 同命令行直接 ld：50.7 ms（gc）vs 86.1 ms（无 gc） |
| `as` | ~3 | 1% | `[timing] cc=1.4 ms` + 进程 2.7 ms |
| 编译器本体（check+lower+opt+codegen） | 5.3 | 2% | `asm -O2` 5.3 ms |
| 启动/文件 IO/清单写 | ~5 | 2% | 空文件基线 |

**全缓存命中路径**：`PYADAMAS_TOOLCHAIN_ID=x` 时 **4.3 ms**（module+program cache 全中），不设时 **161 ms**（37×）。

### 1.4 合成语料 scaling（同窗口 min，单位 ms）

**(a) 多函数（每函数 3 行）**

| n 函数 | tokens | ast | check | ir -O0 | ir -O2 | asm -O2 |
|---|---:|---:|---:|---:|---:|---:|
| 640 | 11.1 | 13.4 | 13.9 | 25.6 | 35.1 | 77.8 |
| 2560 | 32.1 | 48.6 | 50.4 | 112.4 | 156.5 | 353.7 |
| 10240 | 123.0 | 235.3 | 280.7 | 568.0 | 907.9 | 1848.0 |
| 640→10240（16×） | 11.1× | 17.6× | 20.2× | 22.2× | 25.9× | 23.8× |

→ 各阶段约 n^1.05–1.18（轻微超线性，归因缓存/分配而非算法）。n=10240 时 asm -O2 产生 **1,700,194 行**汇编，`as` 实测 **2614 ms**。

**(b) 单函数 if 分支数（每分支 2–3 块，O2 重负载形状）**

| n if | nb | ir -O0 | ir -O2 | opt=Δ | asm -O0 | asm -O2 |
|---|---:|---:|---:|---:|---:|---:|
| 1280 | ~2562 | 25.6 | 110.1 | 84.5 | 54.1 | 189.6 |
| 2560 | ~5122 | 56.6 | 435.1 | 378.5 | 145.6 | 702.5 |
| 5120 | ~10242 | 144.5 | 2370.5 | **2226.0** | 454.1 | 3812.2 |
| 2× 步进比值 | | 2.2× | 3.95×/5.45× | **4.48×/5.88×** | 2.57×/3.12× | 3.70×/5.43× |

→ opt 指数 ≈ **n^2.2–2.6**（趋向 O(nb³)：`rotate_loops_function` 外层 24 轮 × 每轮 O(nb²)）；codegen 在 nb 大时也超线性（O0 下 2.57–3.12×）。

**(c) 类数/继承/全局（略）**：宽类 2560 个：check 186 / ir 339 / asm 668 ms，近线性（0.15 ms/类）；深继承链 64→256 层：check 8.7→33.6 ms（n^1.4，C3 朴素合并）；2560 个模块级全局：线性。

**(d) 多模块项目（串行，`PYADAMAS_TOOLCHAIN_ID=x` 排除哈希）**

| 项目 | --rebuild | 全缓存命中 |
|---|---:|---:|
| flat 8 模块 | 142.0 | 6.6 |
| flat 32 模块 | 225.6 | 6.6 |
| flat 128 模块 | **621.7** | **13.1** |
| chain 128（导入链） | 697.3 | 20.9 |

→ 每模块 rebuild 边际 ≈4.05 ms（as 进程 + check/lower/codegen + IO）；缓存命中 0.1 ms/模块（优秀）。

### 1.5 汇编文本组成（`asm -O2`；注释与伪指令都不可删：前者是输出语义一部分，后者是 CFI/数据）

| 文件 | 行数 | 注释行 | 伪指令行 | `.quad`/`.long` | 字节 | `as` |
|---|---:|---:|---:|---:|---:|---:|
| 234_re_opt.py | 16,408 | 3,165 (19.3%) | 4,220 (25.7%) | — | 339 KB | 25.5 ms |
| 403_decimal.py | 57,780 | 7,684 (13.3%) | 12,712 (22.0%) | — | 1.21 MB | 77.8 ms |
| flat 640 函数 | 106,594 | 8,352 (7.8%) | 48,795 (45.8%) | 38k+36k | 1.98 MB | 128.9 ms |
| flat 2560 函数 | 425,314 | 33,312 (7.8%) | 194,715 (45.8%) | 38,437 | 8.05 MB | 611.1 ms |
| classes_wide 2560 | 589,554 | 28,226 (4.8%) | 386,827 (65.6%) | 161,342 | 10.27 MB | 761.6 ms |

→ `as` 成本 **1.2–1.6 µs/行**（≈65–76 µs/KB），严格线性；数据/CFI 伪指令占输出 26–66%。

### 1.6 callgrind 归因（Ir；命令见附录 A）

| 样本 | 热点 | 占比 |
|---|---|---|
| queue_sim `build` | `driver/progcache.cpp:detail_hash_file` | **97.9%** |
| big2560 `ir -O2`（1780 M Ir） | rotate_loops 31.3% / ifconv 24.9%（两次）/ version_bounds_affine 20.1% / forward 2.5% | 前三项 **76%** |
| 234_re_opt `ir -O2`（836 M Ir） | licm 合计 **89.9%**（self 19.8%）；compute_dom 56.0%、build_cfg 3.0% | licm **64 次** compute_dom |
| flat2560 `ir -O2`（595 M Ir） | forward_slot_loads 15.6%（2 次）/ inline 5.5% / cse 3.7% / forward_global 2.7% | 小函数 per-pass 固定开销 |
| classes_wide640 `asm -O2`（333 M Ir） | generate_asm 53%；emit_function 29.7 / gen_block 10.5 / gen_inst 8.3 / closure_shim 8.3 / caches 5.6；malloc/free/new≈23%、`line()` 9% | 分配/字符串型 |
| big2560 `asm -O0`（411 M Ir） | generate_asm 65%；emit_function 59%；assign_vreg_slots 32.4%；memset 13.6% | 基本块数平方型 |

---

## 2. 评估框架（为什么是这 6 维）

1. **渐进复杂度类**：每阶段 T(n) 主项+数据结构。判据：n 4× 时时间 ≤5×（噪声容差）算线性；>6× 必有超线性项。
2. **最坏输入形状**：按 (a) 文件/函数数、(b) 单函数块数、(c) 表达式嵌套、(d) 类数/继承深度、(e) 模块数/导入链 五轴缩放。
3. **固定成本/常数**：与输入无关的每次调用开销（启动、缓存键、工具链探测、链接）。判据：空输入基线是否可忽略。
4. **外部工具成本**：as/ld 占总墙钟比例与线性度——这是“自己出汇编”的既定税。
5. **增量/缓存/并行**：命中路径绝对成本、多模块是否并行、理论加速比与障碍。
6. **复杂度治理**：最坏形状回归测试、时间基线、pass 预算。没有它前五维半年后作废。

---

## 3. 逐项分析

### C1 【P0·固定成本】每次 build 哈希自己的 313 MB 二进制 = 166 ms

- **症状**：全缓存命中也要 161 ms；`--rebuild` 227 ms，而真正编译只要 5 ms。
- **证据**：callgrind `detail_hash_file` 97.87% Ir；`src/driver/build_cache.cpp:100` 的 `toolchain_id()` 内 `:138-139` 对 `/proc/self/exe`（313,895,080 B）和 rt.o 做 FNV；调用点 `src/driver/build.cpp:405`（try_cache）、`:946`（progcache key）、`src/driver/build_manifest.cpp:191`（写 manifest）。A/B 实测 227.5 vs 61.7 ms（`PYADAMAS_TOOLCHAIN_ID=x` 提前返回）。
- **根因**：把“工具链身份”实现成“对完整二进制做哈希”；二进制因 `-g` 调试信息膨胀到 313 MB（`file` 显示 with debug_info, not stripped；build.ninja FLAGS 含 `-g -O3`），每个 build 进程重算一次（进程内 static 只省同一进程第二次）。
- **方案（最小）**：优先读 ELF `.note.gnu.build-id`（链接器已写入，64 B）；无 note 时读构建期 `pyadamas_build_id.h`（版本+构建时间+rt.o 指纹）；都无才回退现哈希。保留 `PYADAMAS_TOOLCHAIN_ID` 逃生口。
- **成本/风险**：20–40 行+一条构建规则；风险只在缓存正确性（0.951 刚踩过“开关不进指纹→静默错产物”），必须加 miss 回归。
- **验收**：命中路径 <10 ms；`--rebuild` 单文件 ~60–70 ms；改编译器源码重链接后必须 miss；全语料 asm sha256 不变。

### C2 【P1·固定成本】`ld` 每程序 ~49 ms + `as` 每模块一次进程

- **症状**：小项目 build 的 ~20% 是链接；每模块都 fork `as`（`src/driver/build.cpp:333` 用 `std::system` 包一层 `sh -c`——strace 一次 build 6 个进程：pyadamas+sh+as+sh+ld）。
- **证据**：同命令行直接 `ld` 50.7 ms（gc）vs 86.1 ms（无 gc）；`ld --version` 4.2 ms → 余下 ~46 ms 处理 rt.o（`readelf -S` = **2407 个 section**）；`as` 进程 floor ≈2.7 ms（`as --version`）。
- **根因**：运行时对象被 `ld -r` 合并成单个 rt.o（2407 section），每次链接全量扫描；AS 工序没合并。
- **方案**：① 合并 `as` 调用（每 worker 一次/无依赖模块一次；需验证 `.section` 状态隔离）；② 不要拆 archive——**实测更慢（94.7 ms vs 57.9 ms）**；③ 链接固定成本基本是 ld.bfd 地板，除非内嵌链接器（已判负，不做）。
- **成本/风险**：①低风险、收益有限（128 模块省 ~0.3 s）；②已实测否。
- **验收**：128 模块 rebuild 的 as+ld 段下降；产物逐字节不变。

### C3 【P0·算法】opt 对“单函数多分支”的 O(nb²→nb³)，本次最大算法问题

- **症状**：opt 时间随单函数块数超线性：n if=1280/2560/5120 → opt=84.5/378.5/**2226** ms（2× 步进 4.48×、5.88×）。
- **证据**：callgrind big2560：`rotate_one_loop` 31.3%（`src/opt/loop.cpp:875`：每 h 做整图 DFS + 全块扫描找外部前驱/唯一回边/外部使用；外层 `rotate_loops_function:1036` 最多 24 轮）；`if_convert_accumulators` 24.9%（`src/opt/ifconv.cpp:110`：每 branch 候选调 `pred_count`（`:86`）扫全函数；尾部合并 `while (merged)` 又 O(nb²)）；`version_bounds_affine_function` 20.1%（`src/opt/intloop_bce.cpp:1080`（R34 前 `:862`），`il_compute_dom`（`src/opt/intloop_bce.cpp:99`）是 **nb×nb char 矩阵**，O(nb²) 内存、8 轮）。
- **根因**：三个 pass 的“候选集”都是“所有块/所有分支”，每候选做一次全函数分析；没有一次 CFG 扫描把候选筛出来。这是**算法复杂度**问题而非容器问题（0.34x 的 bitset 只覆盖了 loop.cpp 的一份实现）。
- **方案（最小）**：① rotate：先一次 SCC/回边目标扫描，候选为空时 O(nb) 返回（无回边→原逻辑必然 continue，语义等价）；② ifconv：入口预计算 pred_count 数组，转换时增量维护（C 删分支、C 新增 jump 到 M：M 计数不变、T 计数减一）；③ bce：`il_compute_dom` 复用 loop.cpp 的 bitset 版（或抽 `common/` 一份）。
- **成本/风险**：~150–250 行；语义不变，但 rotate 预过滤要小心“块布局与回边方向不一致”的极端 IR（验收靠 asm 逐字节）。风险低-中。
- **验收**：三组合成形状（纯分支/纯循环/混合）指数 ≤1.2；callgrind 三项 <5%；全语料 asm sha256、difftest。

### C4 【P0·算法】LICM：64 轮 × compute_dom；234_re_opt 的 90%

- **症状**：234_re_opt（562 块/912 指令）`ir -O2` lower 段 121.7 ms，而 `ir -O0` 只 ~2 ms（下界）；opt 占 90%+。
- **证据**：callgrind：`licm_function` inclusive **89.85%**（751 M/836 M），`compute_dom` 56.0%（**64 次**，正好 `src/opt/loop.cpp:771` 的 guard 上限）；`build_cfg` 64 次 3%；该文件 82 条回边（脚本数出）。`licm_function` 每轮只 hoist 一个循环就 break 重算（`:802`）。
- **根因**：不动点写成“一次改一个循环 + 重建整个 CFG/支配分析”，cap=64；compute_dom 本身是 O(nb³/64 + 分配) 的朴素迭代（每次构造 nb 个 DomSet vector，malloc/free 占 20%+）。
- **方案（最小）**：一轮里对所有候选循环各调一次 `hoist_loop`（新块 append 到块表尾、旧块下标不变、旧 dom 对其它循环仍有效——hoist 只在循环入口插 preheader，不改变旧块间支配关系），轮数从“循环数”降到“层叠深度”（通常 1–2）。第二步再评估 Cooper-Harvey-Kennedy idom+祖先区间判支配。
- **成本/风险**：批量 ~20 行；CHK ~150 行。**注意**：`docs/compile-speed-throughput.md` §5.4 曾说 compute_dom 只占 1.6% “本轮不做”——那是**语料平均口径**；本次证据是**单文件最坏口径**（234_re_opt 56%）且 64 轮放大，前提变了，不是重复判负实验。
- **验收**：234_re_opt opt 段 → ~10–20 ms（估算）；callgrind compute_dom 调用 64→≤4；全语料 asm sha256 不变。

### C5 【P1·算法×形状】codegen 在超大函数上的两个 O(nb²)

- **症状**：big5120 `asm -O0`=454 ms（`ir -O0` 144.5），codegen 占 2/3；callgrind big2560：`assign_vreg_slots` 32.4%、memset 13.6%、emit_function 59%。
- **证据**：`src/backend/regalloc.cpp:112 assign_vreg_slots()` 为每块分配 live_in/live_out/use/def 位集（nb×nb/8 字节，5121 块 ≈13 MB 位集流量）；`src/backend/regalloc_loop_depth.h:21 block_loop_depth()` 建 nb×nb `reach` uint8 矩阵 + `dom` char 矩阵（5121 块 ≈26 MB×2），只为算循环嵌套深度。
- **根因**：两个辅助分析假定“块数小”；真实语料中位 24 块没问题，但生成代码/笔记本展开可达数千块。
- **方案**：① `block_loop_depth` 用一次 DFS 求回边+区间深度（或复用共享 CFG 工具），删 nb² 矩阵；② `assign_vreg_slots` 的 liveness 只对“有活跃 vreg 的块”分配稀疏位（或按块区间存活列表），**不**改分配算法——`docs/regalloc.md`/`next-round-plan.md §4` 已判负“图着色 / LiveInterval 第三层”，不要借机重开。
- **成本/风险**：①~50 行低风险；②中等风险（liveness 正确性影响生成码）→ 只做“矩阵→按需”形状优化，保持判定逐位不变，asm 对照兜底。
- **验收**：big5120 `asm -O0` 454→~200 ms（估算）；全语料 asm sha256；12 基准性能不回归。

### C6 【P1·常数】pass 管理与 per-function 固定开销（24 个注册点、每函数 ~23 次 pass）

- **症状**：多小函数语料上 opt 的时间不是花在变换上，而是每 pass 每函数建表。flat2560 `ir -O2` callgrind：`forward_slot_loads` **15.6%**（被调 2 次），`inline` 5.5%，`cse` 3.7%，`forward_global` 2.7%；malloc/free/new ≈22%。
- **证据**：`src/opt/forward.cpp:39-56`：`forward_within_blocks` 无条件为整函数建 `unordered_map<VReg, vector<int>> use_blocks`，即使函数里一条 load.slot/store.slot 都没有；`:303-317` 的 thread_branches 同样问题。`src/opt/opt.cpp` 有 **24 个 `opt_stats_run` 注册点**，fold/inline/forward_slot_loads/ifconv/fuse_dict_tryget 各跑 2 次（默认 `-O2` 实际 ~23 次 pass 调用/函数）。
- **根因**：没有“函数事实摘要”（FunctionFacts）：每个 pass 各自重新扫指令、各自建哈希表。
- **方案（最小）**：opt 入口一次线性扫描产出每函数 bitset：has_slot_op / has_global / has_branch / has_loop / has_call / has_dict / has_float_convert；每个 pass 入口 `if (!facts.has_x) return;`；先做 forward 与 cse。再进一步可把重复 pass 条件化。
- **成本/风险**：~100 行、语义不变；风险低。与 0.34x“换容器”不冲突，是下一层常数优化。
- **验收**：flat 多函数 opt 降 15–25%（估算）；callgrind forward 占比 <5%；全语料 asm sha256 + 12 基准输出一致。

### C7 【P1·常数】codegen：语料最大单项（26%），分配/字符串型

- **症状**：语料 codegen 1175.7 ms（26.2%），编译器内部最大单项；classes_wide640 callgrind：malloc/free/new ≈23%、`AsmGen::line()` 9%、`pa_format` 1.8%、`comment_inst` 2.3%、`emit_closure_shim` 8.3%。
- **证据**：`src/backend/comment.cpp`（每指令一条注释，是 asm 语义一部分，**不能惰性化**——已判负）；`MachFunc/MItem` 每指令一个 `std::string`；`docs/compile-speed-throughput.md §5.2` 记录 malloc/free ~7%、估收益 2–3% 不划算（那是 0.34x 数据；现在语料 codegen 涨到 26%，值得重新量化）。
- **根因**：文本生成按“行”增长 + 每指令至少一次堆分配；`line()` 用 string append。
- **方案**：① 先补一次分配归因测量（本次 hotspot 分散，没定位到单一函数）；② 若做，给 `MItem::text` 换 arena/偏移表示或让 `line()` 直写大 buffer（会动 backend/mach_instr.h + comment 路径）。
- **成本/风险**：结构性改动，中高风险；必须 asm 逐字节不变。优先级低于 L1/L2。
- **验收**：callgrind codegen 分配类占比 <15%；asm sha256 全同。

### C8 【P2·已做对】词法/语法/desugar：线性，且深度有上限

- **事实**：`tokens/ast` 基本线性（flat 640→10240：11.1×/17.6×，n 16×）；`src/syntax/parser.h:112-133` 有 `kMaxExprDepth=200 / kMaxUnaryDepth=200 / kMaxChainDepth=800`；实测 400 层括号、1200 项链报 `expression nested too deeply` 而非爆栈。
- **判断**：**正确设计，不要动**；`desugar` 单遍；syntax 占 20% 主要是每文件固定成本（中位 2.3 ms，含 lexer token 分配）。
- **可选（P2）**：token 的 `std::string text` 对 NAME/STRING 每 token 一次分配；未来做 per-token arena 可省 20–30% 语法阶段（估算），但收益远小于 L1/L2。

### C9 【P2·算法】typecheck：C3 朴素合并 + result-hint 全量重查

- **症状/证据**：深继承链 96/128/192/256 层：check=8.7/12.1/19.8/33.6 ms（n 2.67× → 3.86×，n^1.4）；`src/typecheck/classdef.cpp:12 c3_merge` 是“找 head + `erase(begin())`”朴素实现（每类 O(mro²)，链深 d 总 O(d³) 趋势）。result-hint 用“整模块重建 TypeChecker 再 check_once”做不动点（`src/typecheck/infer.cpp:45-90`），rounds 上限 `func_defs_.size()+16`（理论 O(rounds×n)）；实测 120 文件里 107 个 1 轮、11 个 2 轮、1 个 3 轮、1 个 7 轮（515_stdlib_a 8 次 round-boundary），**真实语料影响很小**（typecheck 总占 8.3%）。
- **判断**：C3 保持朴素实现可接受（>100 层继承是生成代码形状）；result-hint round 数应记录+告警（已有 `PYADAMAS_TYPE_STATS`），不建议现在重构。
- **最小方案（若做）**：TypeChecker 增加“按函数脏标记 + 只重查受影响 def”而非整模块重建；收益估算 <1% 总时间。

### C10 【P1·外部成本】`as`：40% 编译时间，且严格线性

- **事实**：语料 260 文件：编译器阶段 4483 ms，`as` **3023 ms（40.3%）**；单文件 flat10240：1.70 M 行 asm、编译器 asm -O2 1848 ms、`as` **2614 ms**；µs/行 1.2–1.6，近完美线性。
- **组成**：注释 5–19% 行、伪指令 22–66% 行（CFI 与 `.quad/.long` 数据表占大头）；注释不可删（是 asm 输出语义，已判负“注释惰性化”），CFI/数据是功能需要。
- **判断**：这是“自己出汇编、交给 GNU as”的既定税。**不要**建议内嵌汇编器/链接器（`docs/next-round-plan.md §3` 已判负：“另一个量级”）。可做的削峰：① 合并 `as` 调用（C2）；② 评估数据段连续标量合并（收益未知，需后端评估）；③ 补测 -O0 vs -O2 的 asm 行数差（未测）。
- **验收**：任何 asm 文本缩减必须证明产物行为一致（difftest + 12 基准输出+套件），否则不做。

### C11 【P1·架构】多模块串行；并行理论 4–8×，障碍清楚

- **事实**：`src/driver/build.cpp:873` 串行 `for (auto* u : p.order)`；src 无 `std::thread`；flat128 rebuild 621.7 ms、边际 4.05 ms/模块；每模块一次 `as` 进程（~2.7 ms 启动 + 解析）。
- **障碍**：① 模块间接口依赖（`u.deps` 需被依赖模块先 lower 出 `ModuleInfo`）→ 只能按 DAG 层并行；② 每模块独立 `as`（可并行）；③ 诊断顺序（按模块名排序缓冲）；④ 缓存原子写已具备（`write_atomic`/flock）；⑤ `p.needs_unknown_index` 等旗标跨模块聚合（两阶段：并行 lower 后串行 merge）。
- **理论加速比（估算）**：128 独立小模块 621.7 ms，其中 ld ~50+startup ~2 串行 → 可并部分 ~570 ms；4 worker ≈160+50 ≈**210 ms（3×）**；8 worker ≈120+50 ≈170 ms（3.7×）。
- **风险**：可复现构建/诊断顺序/CI 并发（checkall 已有 flock 纪律）。
- **P1-C2 现状（实测判负 + 安全子集）**：`PYADAMAS_JOBS` 仍只并行 finish（as+落盘）。新增 `PYADAMAS_JOBS_EMIT=1`（默认关，需 `PYADAMAS_JOBS>1`）：只把**无 import 的自包含模块**整段并行（front/lower/codegen/as+落盘）；带 import 的模块保持串行。原因不是数据竞争而是**可见顺序语义**：typecheck/lower 会写导入类接口上的 `ClassInfo::needs_dict`，后续模块的 typecheck/lower 读它并影响生成代码——加 atomic 只能消除 UB，不能消除「谁先写」对产物的影响。要整段 emit 并行，必须先把该分析改成每模块独立（或 DAG 上的确定性不动点），不是本轮范围。

### C12 【P2·固定成本】进程启动 2.0–2.2 ms/次，语料占 12.7%

- **事实**：空文件各模式 min≈2.0 ms、p50≈2.3 ms；259 文件语料 569.8 ms（12.7%）；对 `check`/`asm` 这种单文件工具用法是纯固定税。
- **根因**：未细分（313 MB 带调试信息二进制的映射/动态链接、静态初始化、iostream/env 探测都可能有份）。
- **方案（可选）**：批量模式（一次进程处理多文件；前端基线脚本目前逐进程）；或评估 strip 对启动的影响（`/usr/bin/time -v` 的 page faults 对比）。

### C13 【P2·缓存】缓存命中路径本身很好，但被 C1 掩盖

- **事实**：全缓存命中 4.3 ms（单文件）/13.1 ms（128 模块）——设计正确：键含源码内容哈希 + 22 个 codegen 开关（`src/driver/build_cache.cpp:107-133`，0.951 修的静默错值雷）；接口 encode 后还做一次 decode 自检（`src/driver/build.cpp:713`）——正确性投资，保留。
- **可省**：`progcache_key` 每次对每个 .o 做哈希（`src/driver/progcache.cpp:132`，rt.o 1.6 MB+用户 .o），小程序 ~1–2 ms，可接受。
- **判断**：缓存子系统是本次评审最扎实部分；**不要为了速度弱化键**。

### C14 【P1·治理】没有复杂度回归防线（本组最担心的长期风险）

- **事实**：`perf_event_paranoid=4` → `perf stat` 不可用（`docs/next-round-plan.md §0` 也记录）；`tools/checkall.sh --perf` 只对 12 个运行时基准，不对编译器自身；唯一大函数样本 `tests/run/234_re_opt.py`（562 块），5121 块形状无人覆盖。
- **证据**：本次三个 O(nb²→³) pass 都是“语料平均 1.6%”掩盖的“单文件 56%”。
- **方案（最小）**：`tools/` 加 `complexity_smoke.sh`：合成 6 形状（多函数/大函数/深嵌套/宽类/深继承/多模块），记录 tokens..asm 各阶段时间，对 4× 步进算指数，超阈值（>8×）告警；不进 checkall 硬门禁（机器噪声 2–3×），进“发版记录”。
- **成本/风险**：脚本 ~150 行、不碰编译器；风险零。

---

## 4. 目标状态与迁移序列

### P0（本轮/下轮，语义零变化 + asm 可对照）

1. **C1 toolchain_id**：解锁一切——缓存命中 37×、单文件 build 3.7×。
2. **C3 三处 opt 预过滤 + C4 LICM 批量**：解锁大函数——最坏 6–10×，语料 opt −20%（估）。
3. **C6 forward/cse early-out**：小函数语料 opt −15–25%（估）。

P0 之间互不依赖；C3/C4 先做（验收都是 asm sha256，可一次过闸门）。

### P1（需要架构决定）

4. **统一 CFG/支配工具**：把 loop.cpp 的 `Cfg/build_cfg/compute_dom` 抽成 `opt/cfg.h` 一份，intloop_bce 与 backend/regalloc_loop_depth 复用（C3-③/C5-① 的前置）。
5. **模块级并行 + as 合并**（C11）。
6. **codegen 分配优化**（C7；先补分配归因测量再决定）。

### P2（可选/长期）

7. CHK idom + 区间支配（C4 第二步，只在批量后仍占 >10% 时做）。
8. 复杂度 smoke 门禁（C14）。
9. 批量多文件模式（C12）。

**先做什么才能解锁什么**：C1 纯收益不阻塞；C3/C4 依赖“asm 逐字节对照”验收流程（仓库已有）；P1-4 建议**先抽公共再改三处**，否则会存在第三份 dom 实现。

---

## 5. 保留清单（这些是对的，明确不要动）

1. **七阶段单向管线、AST 不带类型、类型查侧表**（`docs/architecture.md`）：所有 scaling 表明阶段边界清晰，无跨阶段回扫。
2. **IR 自带类型、非 SSA 的“可变槽位+vreg”**（`docs/ir.md#为什么不是-ssa`）：本次所有热点都不是 SSA 能解决的，且已判负，不动。
3. **类布局唯一真相（ClassInfo）**：C3 朴素合并可接受；布局/槽位分配不要为编译速度改动。
4. **parser 深度上限（200/800）**：把最坏输入变成清晰报错，是正确的鲁棒性设计。
5. **`loop.cpp` 的 bitset 支配 + hoist_loop 定长数组化**（0.34x 的 46.8% 提速成果）：不要回退容器；本次要改的是**候选集与轮数**，不是容器。
6. **direct-as / direct-ld**（`src/driver/link.cpp`）：已省 gcc 驱动/collect2 的 11 ms，保留。
7. **progcache/modcache 的键设计**（源码内容哈希+全部 codegen 环境变量+接口 hash+原子写/有界 GC）：0.951 修的是静默错值级问题，速度优化不得削弱键。
8. **注释逐指令、CFI、`.quad` 数据表**：是 asm 输出/调试/异常语义的一部分，已判负“注释惰性化”，不要为 as 时间删。
9. **`PYADAMAS_TIMING`/`PYADAMAS_OPT_STATS` 诊断设施**：本次所有归因靠它们；保持默认零成本。

---

## 6. 开放问题（≤5）

1. **编译器二进制形态**：`build/lead` 是 313 MB 带 `-g`（每次 build 哈希它 166 ms）。是否统一“发布/日常”两种产物（release 默认 strip 或 `-g1`）？还是先只改 toolchain_id（推荐）？
2. **大函数是否支持形状**：单函数 10k 基本块目前要 2.5 s opt 且无告警。要不要加“块数超阈值（如 >2000）打 note/建议拆分”？还是必须无条件支持（生成代码场景）？
3. **优化 pass 预算**：是否允许“函数越大 pass 越少”（如 >4000 块跳过 rotate/ifconv/BCE 某些轮次）换编译时间？需要 owner 明确“编译速度 vs 生成码质量”优先级。
4. **并行编译确定性**：多 worker 时缓存写入/诊断顺序/`-j` 缺省值，是否接受“按模块名排序”的确定性方案？
5. **`as` 成本接受度**：40% 是外部 GNU as。是否把“合并 as 调用/减少伪指令”列为下轮目标（收益估 5–10%），还是承认它是地板、转向并行与固定成本？

---

## 附录 A：复现命令（全在 /tmp，不写仓库）

```bash
cd /src/luo-proj/pyadamas && git log --oneline -1 && ls -la build/lead/pyadamas
export PYADAMAS_CACHE_DIR=/tmp/arch-cache
# 1) toolchain hash A/B（单文件 build 成本栈）
for i in 1 2 3; do /usr/bin/time -f '%e' taskset -c 24 build/lead/pyadamas build -O2 --rebuild -o /tmp/a.bin bench/realistic/queue_sim.py; done
PYADAMAS_TOOLCHAIN_ID=x taskset -c 24 build/lead/pyadamas build -O2 --rebuild -o /tmp/a.bin bench/realistic/queue_sim.py
# 2) callgrind 归因
valgrind --tool=callgrind --callgrind-out-file=/tmp/cg.out build/lead/pyadamas ir -O2 tests/run/234_re_opt.py >/dev/null
callgrind_annotate --inclusive=yes /tmp/cg.out | head -40
valgrind --tool=callgrind --callgrind-out-file=/tmp/cgb.out build/lead/pyadamas build -O2 --rebuild -o /tmp/q.bin bench/realistic/queue_sim.py >/dev/null
# 3) 合成 scaling（/tmp/archc/gen.py + scale.py，本组脚本）
python3 /tmp/archc/scale.py big 1280,2560,5120     # 单函数 if 块数
python3 /tmp/archc/scale.py flat 640,2560,10240   # 函数数
python3 /tmp/archc/corpus_chain.py                # 259 文件阶段预算 -> /tmp/archc/chain.tsv
# 4) as/ld 单独计时
/usr/bin/time -v as --64 -o /tmp/f.o /tmp/f.s
readelf -S build/lead/rt.o | grep -c 'PROGBITS|NOBITS'   # 2407
# 5) 最坏输入阈值（有界，不爆栈）
python3 /tmp/archc/gen.py nested 400 /tmp/n.py && build/lead/pyadamas check --syntax /tmp/n.py
```

**口径提醒**：本窗口 load 20–40、二进制 21:20 重建、HEAD 漂移（5307291d→6f975ff8→d6551f05）。绝对毫秒只能同窗口比较；比值/占比结论在复测中稳定（opt 超线性 4.48×/5.88× 与 toolchain hash 的 3.7×/37× 在两个二进制上一致）。
