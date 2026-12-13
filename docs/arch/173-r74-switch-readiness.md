# 173 — R74 默认翻转就绪度复核（G0–G5 实跑）与默认翻转 PR 清单（2026-12-13）

> 任务：在 master `edacbf0d` 的**纯新树**上把默认切换门 **G0–G5 全套**重跑一遍，给出逐项 PASS/GAP、
> 默认翻转的**精确剩余清单**、翻转/回滚步骤与**所需人工批准项**，并附「默认翻转 PR 清单」。
> **本轮不改编译器行为代码，也不实际翻默认**（文件范围 `docs/**`；`tools/**` 仅只读/测量）。
> 基线：master `edacbf0d`（R73 末）；工作树 `/src/luo-proj/.wt/r74-switch-gate`（分支 `r74-switch-gate`）。
> 口径：除非标注「引用」，本文全部数字均为**本树实跑**（命令见 §10）；共享机多轨并行，loadavg 逐窗口记录，
> 绝对墙钟只作同窗口参考。相关：[162 R71 切换计划](162-r71-selfhost-switch-plan.md)、
> [164 R72 切换工程](164-r72-selfhost-switch.md)、[165 回退矩阵](165-r72-fallback-matrix.md)、
> [168 G3 性能审计](168-r73-perf-audit.md)、[169 CI/回滚](169-r73-ci-rollback.md)、[172 R73 结果](172-r73-results.md)。

## 0. 结论（先看这个）

1. **默认翻转判定：不通过。** G0 **PASS**、G1 **PASS**（产品面）；**G2/G3/G4/G5 全为 GAP**。工程通道本身已闭环
   （CI 全量、nightly、回滚演练、双前端包都实跑 PASS），但**用户面三块硬差距**（P0 盲区、覆盖、性能）与
   **发布默认/真 runner/连续夜间证据**未清。
2. **四条阻断（按强度）**：
   - **P0 盲区 13 例**（ungated/直编口径的静默错值/崩溃；3 SIGSEGV + 5 rc=1 + 5 输出差异）——正确性硬门。
     **本轮实测补充**：这 13 例经**带闸 wrapper** 全部 **13/13 自动回退**、输出与 stage0 一致（§4.3.1），即"默认=wrapper+闸"方案下正确性有兜底；但这也意味着**闸不能关**、**不能宣称自举语义等价**、且这 13 例永久占用回退（编译成本+覆盖不升），所以仍是翻默认前必须清零的硬门；
   - **G2 覆盖**：ungated canonical 接受 **458/778（58.87%）**、可运行 **360/778（46.27%）**；经等价性闸后
     wrapper **实际自举接管 -O0 275/778（35.4%）、-O2 176/778（22.6%）**，其余回退——覆盖硬门；
   - **G3 性能**：contract env asm 逐字节 **3/12**、生产 env **0/9**；wrapper 交付的 fib/mandelbrot **1.12/1.36×**
     （>≤1.10 目标），ungated matmul/nbody **2.90/4.66×**，**nqueens 自举 -O2 SIGSEGV（rc=-11；wrapper 下回退）**——产品门 + 一票否决硬门；
   - **G4/G5 工程门**：发布链默认仍是单 C++ 前端、CLI `--asan` 在安装布局缺 `rt_asan.o`（meta 5/6）、
     无真 GitHub runner 证据、nightly 只有 **1 次**实跑（G5 要求 ≥7 晚）。
3. **工程通道已可验收（本轮实跑）**：`ci_selfhost.sh --full` **PASS 186 s**（五步全绿 + 产物 9.4 MB）；
   `nightly_selfhost.sh --quick --matrix` **PASS 194 s**；`selfhost_rollback_drill.sh` **PASS 17.7 s（10 层 / 60 断言 0 失败）**；
   双前端发布包 **9.4 M**（默认单 C++ 包 4.5 M）自检 OK。
4. **一个必须先修的 T0 红灯（非产品回归）**：`tools/p0_guard.py check` 本树 **-O0 9/11、-O2 8/11**（rc=1）；
   根因是 R73 修复后**工具/基线未同步**（`direct_lane` 未带用例 env；2 例 type-tags 现在直编与 wrapper 都正确；
   `mixed_list_nan_identity` -O2 已变 fail-closed REJECT）——主树同版工具同样复现。翻默认前必须同步，
   否则 required check 长期红灯（修复项见 §9）。
5. 精确剩余清单、人工批准项、翻转/回滚步骤见 **§8**；「默认翻转 PR 清单」见 **§9**（本轮**不执行**）。

## 1. 口径与环境

| 项 | 值 |
|---|---|
| 机器 | Linux x86-64，96 逻辑核（共享机，多轨并行）；本文窗口 loadavg 见各节 |
| 树 | `/src/luo-proj/.wt/r74-switch-gate`（分支 `r74-switch-gate`，base `edacbf0d`；未改代码，仅本文件 + index 入口） |
| stage0（C++） | `build/r74-switch-gate/pyadamas`：`pyadamas 0.952`，**10,720,080 B**，sha256 `a636d303d98598ab…` |
| rt.o | **1,830,632 B**，sha256 `dad3aa5342c0194f…` |
| L5（自举编译器拼合源） | **86,083 行 / 3,360,749 B**，sha256 `6c44244f8793b000…`（`selfhost_splice.py gen` 34.9–66.2 s，视负载） |
| seed（自举二进制 = stage0 `-O2` 编 L5） | **22,371,248 B**，sha256 `4d8c318d58b18425…`（state root `build/r74-switch-gate/sw`） |
| wrapper（薄驱动，自举优先 + 等价性闸 + 自动回退） | **15,530 B**，sha256 `2ca3c14ecf7af28d…`；artifacts 内 stdlib 57 个 `.py` |
| 工具链 | GNU as 2.46；cc 15.2.0；python3 3.14.4 |
| 语料 | `tests/selfhost/asm_cases` 572；`e2e_cases` 36 + `io_cases` 10；`tests/run` **778** |
| TMPDIR | `build/r74-switch-gate/tmp`（磁盘卷；`/tmp` 是 tmpfs，沿用 R69 事故防护） |
| 构建 | `cmake -S . -B build/r74-switch-gate -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/r74-switch-gate -j8` |

路径契约：L5 绝对路径进产物，**seed sha 随 state root 路径变化**；同路径重建 sha 稳定（§2.1）。
可跨构建比较的是 L5 sha（与路径无关）+ canonical 逐字节 + fixedpoint。

## 2. G0 构建面 — PASS

### 2.1 seed 同路径可复现（本树两次独立 `--build`）

| 时点 | 命令 | L5 | seed |
|---|---|---|---|
| 首次构建 | `selfhost_switch.sh --build` | 86,083 行 / 3,360,749 B（34.9 s） | **22,371,248 B / sha256 `4d8c318d58b18425…`**（seed 36.1 s，总 75.8 s） |
| nightly 同 root 重建 | `nightly_selfhost.sh --quick --matrix --root build/r74-switch-gate/sw` | 同 L5 sha `6c44244f…`（负载下 66.2 s） | **22,371,248 B / sha256 `4d8c318d58b18425…`（相同）** |

- artifacts `manifest.json`（schema `pyadamas-selfhost-switch/1`）写全 stage0 版本/sha、L5 行数/字节/sha、
  seed 字节/sha/档位、git head（`edacbf0d`）、dirty_files=0、回退策略；`sha256sums.txt` 覆盖 4 个 bin。
- 不同 state root 的 seed sha 不同是预期（L5 绝对路径进 DWARF）：`ci-state` → `6cdec9c8…`（22,371,264 B）、
  `ci-full-state` → `7a35f95a…`（22,371,272 B）。**跨 root 比较 seed sha 无意义**（与 169 号同口径）。

### 2.2 stage2 fixed-point（独立 harness 冷跑）

`bash tools/bootstrap_fixedpoint2.sh --fixedpoint --stage0 build/r74-switch-gate/pyadamas --no-cache`（work 固定绝对路径）：

| 判据 | 本树实测 |
|---|---|
| [1] amalgam（L5） | 86,083 行 / 3,360,749 B，sha `6c44244f8793b000…`（生成 48.9 s） |
| [2] stage1 构建（stage0 -O2 编 L5） | 22,371,280 B，sha `5d6b36ab2ce81218…`（49.9 s；路径与 state root 不同故 sha 异于 §2.1） |
| [7] **P1 == P2** | **5,759,737 行 asm 逐字节相同**，sha `c67a6fb957b4e777…` |
| [7] **stage2 == stage3** | 均为 **30,143,832 B**，sha `3600cdbc899d696a…` |
| [9] 行为等价（stage1 vs stage2，stdout+rc） | **16/16 相同，diff=0，asm_diff=0** |
| 总判定 | **RESULT: OK / verdict=verified**；冷跑 5 m 55.7 s（高负载窗口，含 L5 生成 48.9 s + stage1 49.9 s + stage2 48.3 s + stage3 35.5 s） |

### 2.3 判定

**G0 PASS**：seed 同路径重建 sha 稳定 + manifest 完整 + P1==P2 + stage2==stage3 + 行为等价 16/16。
（唯一注意：两次 seed 构建的**耗时**受负载影响 75.8 s → 121 s，但产物 sha 不变。）

证据命令：§10.1；JSON：`build/r74-switch-gate/sw/artifacts/manifest.json`、`build/r74-switch-gate/fp.json`。

## 3. G1 功能等价 — PASS（产品面）

### 3.1 全量切换验收（`selfhost_switch.sh --verify --tests-run-target 0 --jobs 12`）

| 项 | 结果 | 耗时 |
|---|---|---|
| canonical -O0（seed canonical asm+IR vs stage0 -O0 契约 env，逐字节） | **572/572 PASS**，fail_kinds={} | 2.45 s |
| M4 信息项（seed -O2 canonical asm vs stage0 -O2 契约 env；不参与 PASS/FAIL） | **569/572 = 99.5%**，3 失配 | 1.86 s |
| e2e/io（安装布局 wrapper build+run vs CPython3） | **46/46 PASS**（走自举 46 / 回退 0） | 1.33 s |
| tests/run -O0（wrapper vs 纯 stage0 同档 build+run，stdout+rc） | **775/778 PASS**（自举 **275** / 回退 **500** / skip 3；**0 不一致**） | 30.2 s |
| tests/run -O2（默认档） | **775/778 PASS**（自举 **176** / 回退 **599** / skip 3；**0 不一致**） | 55.3 s |
| 总判定 | **RESULT: PASS**（两次独立复跑数字一致；首次空载 65 s / 第二次含负载 91 s） | — |

- skip 3 例 = `340_exc_class_value.py` / `341_io_stringio.py` / `350_traceback_exc_info.py`：**stage0 自身**
  同档 build 失败（`unknown name ValueError` / `annotation Name(file)` 等 lang-gaps 语义），与 164/169 号同源，
  不是自举引入的差异（回退到了 stage0 仍失败）。
- M4 剩余 3 例与 R73 一致（`augassign_subscript_nested` / `for_enumerate` / `for_zip`，引用 172 号）。

### 3.2 `p0_guard` 三口径守卫 — 工具/基线 GAP（非产品回归，但当前 rc=1）

`python3 tools/p0_guard.py check`（11 个 P0 最小复现 × -O0/-O2）：

| 档位 | 通过（PASS/KNOWN/FIXED） | FAIL | 结论行 |
|---|---|---|---|
| `-O0` | **9/11** | 2 | `type_tags_repr_unknown.py`、`type_tags_rc_object.py` |
| `-O2` | **8/11** | 3 | 上述 2 例 + `mixed_list_nan_identity.py` |

逐例归因（本树 + 主树交叉复现，均为**工具/基线滞后**，不是 seed 回归）：

1. **2 例 type-tags（`type_tags_repr_unknown` / `type_tags_rc_object`）**：`direct_lane()` 调用 seed 时**没有传**
   用例头 env（`case_env()` 的 `PYADAMAS_TYPE_TAGS=1`），而 `wrapper_lane()` 传了。R73 修好 type-tags 语义后：
   - `PYADAMAS_TYPE_TAGS=1` 下 seed 直编产物 **== stage0 `TYPE_TAGS=1` 产物 == CPython**（手工逐行复验 11/11 行全等）；
   - 无 env（契约口径）下 seed 直编也 == stage0（历史形态）。
   → 两条 lane 跑的是**不同语义口径**，工具却断言 wrapper==direct，必然 FAIL。**wrapper 输出实际是对的**。
2. **`mixed_list_nan_identity` -O2**：直编由「静默错值（rc=1、`False 0 `）」变为 **fail-closed REJECT**
   （rc=2，`asm.py: error: index.get tagged element not modeled in -O2 emitter`）——这是**改善**（不静默错值），
   但 `KNOWN_DIRECT_BAD` 基线只认旧 `(1, 'False 0 ')`，故判 FAIL；基线应更新，并建议把 REJECT/CC_FAIL 归为
   「不回退也不静默」的已知/改善类。
3. **一致性**：主树（`/src/luo-proj/pyadamas`，R73 夜构建 artifacts）同版工具同样 **9/11（-O0）**，
   说明与 172 号记录的「gates 11/11」不一致是**工具/基线版本问题**，需在 R74 由工具 owner 同步后重跑（修复项见 §9）。

**判定**：G1 产品面 **PASS**（canonical/e2e/io/tests-run 0 不一致）；但 **p0_guard 当前是 T0 红灯**，
单列为 G1 的「证据工具 GAP」，翻默认前必须清零。

## 4. G2 覆盖 — GAP

### 4.1 覆盖矩阵（`selfhost_fallback_matrix.py matrix`，778 例，52.1 s）

| 状态 | 用例数 | 占全集 | 说明 |
|---|---|---|---|
| C++ stage0 接受 | **778** | 100% | 回退目标全部可用（stage0_reject=0） |
| └ pa canonical 接受 | **458** | **58.87%** | = 可运行 360 + 接受但链接失败 98 |
|   ├ pa 可运行（canonical + cc 链接成功） | **360** | **46.27%** | 行为对拍样本 |
|   └ pa 接受但链接失败 | **98** | 12.60% | **全部为模块符号未解析**（工具口径单文件 `cc` 链接） |
| └ pa 拒绝 | **320** | 41.13% | **29 个 B 桶** |
| **需要自动回退才能跑** | **418** | **53.73%** | 拒绝 320 + 链接失败 98 |

- 行为对拍（360 可运行）：stdout+rc 相同 **347**、不同 **13（P0 候选，§4.3）**。
- 拒绝原因头部桶：B99 未归因 39、B04 import 模块 32、B13 内建函数/函数值 28、B14 str/bytes 方法 20、
  B07 async/await 18、B18 运算/转换 17、B21 C 互操作 17、B22 语句特性 16……（29 桶全量见 `matrix.json`）。
- **口径提醒**：矩阵的 98 例 link_fail 是**工具层单文件**口径；R73 的模块编译链在 **wrapper/CLI 层**已让其中
  25 例「build+run 与 stage0 逐字节一致」（引用 172 号 §5），所以**用户面实际接管率以 G1 的 wrapper 数字为准**：
  **-O0 275/778（35.4%）、-O2 176/778（22.6%）**。矩阵口径不重复计这 25 例，两者不可混读。

### 4.2 自动回退等价演练（`... fallback --samples 48 --link-samples 16`，5.2 s）

- 样本 **64/64 通过**：48 个拒绝样本覆盖 **29 个桶**（B01–B29）+ 16 个链接失败；回退产物 stdout+rc 与纯 C++ **全等**，
  且回退后实际使用 stage0（`all_used_stage0=true`）。
- 失败 pa 尝试浪费耗时：median **48 ms**、p95 **538 ms**、max **690 ms**、合计 **10.9 s / 64 例**。
  （R72 小例矩阵中位 20–25 ms；本树样本含更多大例，上界与 168 号「大例 ~0.43 s」同量级。）

### 4.3 P0 盲区 13 例（ungated 口径；`bugs` 子命令串行复核）

| # | 用例 | pa rc | 首差（C++ → pa） | 归因 |
|---|---|---|---|---|
| 1 | `139_class_decorator.py` | 0 | L2 `Box` → `None` | lowering_divergence |
| 2 | `204_list_buf_pool.py` | **139** | L1 有输出 → 空（SIGSEGV） | lowering |
| 3 | `239_p3_minor.py` | 1 | L29 stdout 相同、rc 0→1 | lowering |
| 4 | `261_is_none_msgs.py` | 0 | L4 `x` → `None` | lowering |
| 5 | `263_p3_call_tag.py` | 1 | L25 stdout 相同、rc 0→1 | lowering |
| 6 | `283_simd.py` | 0 | L20 `kind 2.0 2.5 2.0 2.0` → `kind 2 2 2 2` | lowering |
| 7 | `406_tuple_element_convert.py` | **139** | L1 `1 2` → 空（SIGSEGV） | lowering |
| 8 | `46_simd_reduce.py` | 1 | L11 输出截断、rc 0→1 | lowering |
| 9 | `506_file_io.py` | 1 | L7 `with_exc 1` → 空（未捕获异常） | lowering |
| 10 | `class_decorator_name.py` | 0 | L2 `Box` → `None` | lowering（139 族） |
| 11 | `deep_nest_destroy.py` | 1 | L7 `link built` → 空 | lowering |
| 12 | `list_self_ref_rc.py` | **139** | L1 `3 1 sx 3` → 空（SIGSEGV） | lowering |
| 13 | `optional_numeric_convert.py` | 0 | L6 `(2+0j)` → `1.0000000000000036j` | lowering |

- 严重度：**SIGSEGV 3**（204/406/list_self_ref）+ **未捕获异常 rc=1 5**（239/263/46/506/deep_nest）+
  **静默输出差异 5**（139/261/283/class_decorator_name/optional_numeric）。
- 13 例 **contract_mask=0**（R73 已修），全部为 lowering_divergence，`ir_contract_identical=false`：
  契约 -O0 IR 也不逐字节 → 带闸 wrapper 会因 asm 不一致回退（**这 13 例是「不走 wrapper / 关闸 / 直编」时的盲区**，
  也是 P0 清单必须清零的理由——修好后才能撤闸或宣称语义等价，并释放回退成本）。
- 与 R73 末数字完全一致（13 例；172 号 §0），无回归、无改善。

### 4.3.1 带闸 wrapper 对 13 例的兜底实测（本轮新增）

`selfhost_switch.sh --build` 装配的安装布局 wrapper（`sw/artifacts/bin/pyadamas`）对上述 **13/13** 逐例
`build -O0` + 运行，并与纯 stage0 同档产物比 stdout：

```text
fallback=13/13  output_same=13/13  bad:（空）
139_class_decorator … optional_numeric_convert 逐例：wrap_rc=0 fallback=1 output=SAME
```

- 结论：**lowering_divergence 类 P0 全部被等价性闸挡住并回退**（`ir_contract_identical=false` ⇒ asm 不一致 ⇒ 回退），
  默认=wrapper+闸时不会把这些错值交付用户；nqueens 自举 -O2 同样在 wrapper 下回退（§5.2 表 `wrapper 路径=回退`）。
- 但这**不是**「P0 可以不清零」的理由：
  ① 闸一旦被关（`PYADAMAS_SELFHOST_UNGATED=1`）、被绕（直编/`asm` 模式/第三方 harness）或未来为降编译成本放宽，
     这些用例立即变成静默错值/崩溃；
  ② 每例都永久占用一次「seed 发射 + 闸比对 + 回退 + stage0 重编」的编译成本；
  ③ 它们全部 `ir_contract_identical=false`，说明 pa lowering 语义仍未对齐，是 M1/M4 收敛的直接缺口。

### 4.4 判定

**G2 GAP**：canonical 接受 58.87%、可运行 46.27%、用户面自举接管仅 35.4%（-O0）；离「接受集 ⊇ C++ 接受集」
（或自动回退覆盖全部差异）还有 **320 拒绝 + 98 链接失败**，且拒绝头部桶（async/import/内建函数/str-bytes）
都是**语言能力面**，不是工具链补丁能绕过的。

## 5. G3 性能 — GAP

### 5.1 asm 逐字节 parity（本树 `tools/pa_o2_e2e.py bench --rounds 5 --no-callgrind --hybrid`，130 s）

| 指标 | 本树实测 | 对照（引用 168） |
|---|---|---|
| bench 总数 | 12 | 12 |
| pa -O0 / -O2 接受 | 10 / **9** | 10 / 9 |
| O2 IR 逐字节（契约 env） | **7/12** | 7 |
| **O2 asm 逐字节（契约 env）** | **3/12**（collatz/fib/mandelbrot） | 3/12 |
| **O2 asm 逐字节（生产 env）** | **0/9**（本树逐例 `stage0 asm -O2` vs `seed canonical --opt-level=2` 全 DIFF） | 0/12 |
| 已成功链接产物 stdout 与 stage0/CPython | **全部相同** | 12/12 |

拒绝/降级 3 例不变：`binary_trees`（annotation `Optional[Node]`）、`fannkuch`（`unsupported: print(...)`）、
`wordfreq`（`-O2 asm fail-closed`：`pa_dict_bump` 不在 rt 表）。

### 5.2 wrapper/seed/stage0 三向 A/B（本树补测关键项；pin-min 7 轮，loadavg 17.8/19.6/15.4，cpu 95）

| 基准 | wrapper 路径 | wrapper/stage0 | seed/stage0（ungated） | 备注 |
|---|---|---|---|---|
| collatz | 自举 | 1.112 | 1.111 | 门内，噪声边界 |
| fib | 自举 | **1.121** | 1.132 | RA 未移植（168：契约 1.23） |
| mandelbrot | 自举 | **1.358** | 1.341 | RA + 向量化寄存器压力（168：1.68） |
| matmul | 回退 | 1.069 | **2.902** | VECT 未移植 |
| nbody | 回退 | 1.134 | **4.658** | VECT 未移植 |
| nqueens | 回退 | 1.049 | **SIGSEGV（rc=-11，stdout 空）** | **一票否决硬门** |

- 读法：wrapper 交付面 6 例中位 **1.12×**、最差 **1.36×**——**超过 ≤1.10 目标**；且中位被 3/6 回退拉低，
  一旦覆盖提升、回退减少，用户面会向 ungated 的 **2.9–4.7×** 退化。
- 跨次漂移：同一脚本在 loadavg 33 的窗口另跑一次（rounds 5）得 fib wrapper/seed **1.21/1.12**、
  mandelbrot **1.90/1.83**、matmul seed 3.47、nbody seed 2.78——**绝对值在共享机上有 ±30% 级漂移**，
  方向与 168 一致；只作量级结论，不作精确回归判据。
- 168 号（引用）主表：ungated 8 例可测 **中位 1.49× / 最差 4.15×（nbody）**；wrapper 12 例 **中位 1.01× / 最差 1.71×**
  （中位达标是 75% 回退的副产品）；归因：**VECT 未移植**（matmul/nbody/spectral 3.47/4.17/2.53×）、
  **RA 未移植**（fib 1.23/mandelbrot 1.68×）、其余后端开关 ≤1.2×。

### 5.3 G3 判定与口径建议

**G3 GAP**：asm 分支（生产 env 0/9、契约 3/12）与比值分支（交付面最差 1.36×；ungated 2.9–4.7×）均未达；
**nqueens 自举 -O2 SIGSEGV 是正确性硬门**（不是性能项），必须一票否决。

建议 R74 按 168 §5.3 **拆四个子门**并在默认翻转 PR 中写死判据：G3-asm（vs 生产 -O2 逐字节，目标 12/12 或显式冻结）、
G3-runtime（wrapper 交付面 12 例中位+最差 ≤1.10）、G3-structural（ungated 中位+最差 ≤1.10）、
G3-compile（编译墙钟 ≤1.5×；引用 168：当前 bench 2.31× / tests-run 中位 2.0×）。

## 6. G4 CLI/发布 — GAP（工程通道 PASS，发布默认与 CLI 边界未闭环）

### 6.1 自举 CLI 端到端（`tools/selfhost_cli_e2e.py`，25.1 s）

| 项 | 结果 |
|---|---|
| accepted 子集 build+run（stdout vs stage0 逐字节） | **24/24**（目标 24，下限 20） |
| rejected 子集（check/build/run fail-closed：非零 + 诊断） | **3/3** |
| 模块链（`import` 纯 Python stdlib） | **module_pass=1**（`106_textwrap`，R73 模块链生效） |
| 跳过（模块源码本身被自举前端拒绝） | 8（`skipped_module`，fail-closed 回退信号） |
| 语义分歧 | **1**（`139_class_decorator`，即 §4.3 P0 #1；canonical 语义债，非 CLI 过程失败） |
| meta 元检查 | **5/6**：`--help` / `--version` / `deps --json` / 未知选项非零 / `-O2` fail-closed 全 PASS；**`--asan build+run` FAIL**：`cannot locate runtime object (rt.o/rt_asan.o)`（安装布局未带 `rt_asan.o`） |
| 总判定 | `RESULT: FAIL`（fails=1，来自 139 分歧）——与 R72 的 24/24+6/6 相比，**新增 1 个真实布局缺口（--asan）** |

- `--asan` 缺口原因：`selfhost_switch.sh --build` 装配 artifacts 只复制 `rt.o`；`--asan` 需要 `rt_asan.o`。
  seed 目录本树也只有 `rt.o`（未构建 asan runtime 对象）。修复=装配/发布布局带 `rt_asan.o`（或 `--asan` 时回退 stage0），
  属 tools/发布层，不动编译器行为。

### 6.2 回滚四层演练（`selfhost_rollback_drill.sh --root build/r74-switch-gate/sw --no-build`）

**PASS 17.7 s，10 层，60 条逐用例断言 0 失败**（本树复跑；169 号记录 13.7–14.1 s）：

| 层 | 结果 | 耗时 |
|---|---|---|
| install（双前端包安装 + 安装后冒烟） | PASS | 552 ms |
| oracle（纯 stage0 6 用例 × -O0/-O2） | PASS | 1364 ms |
| selfhost-normal（自举真实接管，-O0 6/6 无回退） | PASS | 4146 ms |
| forced-fail-fallback（坏 seed rc=3 → 自动回退，stdout+rc == 纯 stage0） | PASS | 1143 ms |
| failclosed（`NO_FALLBACK=1` + 坏 seed → rc≠0，证明坏 seed 真被调用） | PASS | 1171 ms |
| layer1 `PYADAMAS_FORCE_STAGE0=1` | PASS | 1328 ms |
| layer2 `--enable` / `--disable` | PASS | 2889 / 1654 ms |
| layer3 启动器换回 `bin/pyadamas-stage0` | PASS | 799 ms |
| layer4 `git revert` 临时仓库 | PASS | 2278 ms |

### 6.3 CI 闸门（`tools/ci_selfhost.sh`）

| 口径 | 结果 | 耗时 |
|---|---|---|
| `--full`（五步全量 + 阈值） | **PASS**：seed 105 s / verify 19 s（canonical **572/572**、e2e/io **46/46**）/ matrix 58 s（accept **458/778=58.87%**、runnable 360、link_fail 98、reject 320、fallback **32/32**、p0 **13**）/ thresholds **5/5 PASS** / package 1 s（**9.4 MB**） | **186 s** |
| `--no-matrix`（本地快跑） | **PASS**：seed 108 s / verify 8 s（canonical 48/48、e2e/io 12/12）/ package 2 s | 119 s |
| 阈值基线 | `tools/selfhost_ci_baseline.json` 仍是 R73 的 **767 例 / 425 接受 / P0 17**（**滞后**）；本树 5 项检查仍 PASS（accept 58.87% ≥ 54.41、p0 13 ≤ 17），但**应随翻转 PR 更新** | — |

### 6.4 发布包（双前端 vs 默认）

| 包 | 命令 | 大小 | 自检 |
|---|---|---|---|
| **双前端**（本轮实跑） | `make_release.sh build/r74-switch-gate --with-selfhost=build/r74-switch-gate/sw/artifacts` | **9.4 M（9,822,374 B）** | smoke OK：默认 -O2 走回退（import 未建模）、`-O0` 走自举，输出 == CPython |
| **默认（单 C++ 前端）** | `make_release.sh build/r74-switch-gate` | **4.5 M（4,657,584 B）** | smoke OK |

**默认翻转没有发生**：`make_release.sh` 的 `WITH_SELFHOST` 默认仍为 0（只有显式 flag / 环境变量才打双前端）。
（本仓**没有** `release/Makefile`；发布入口就是 `tools/make_release.sh`，PR 清单里按此文件改。）

### 6.5 判定与未接项

**G4 GAP（窄）**：工程通道（安装/启用/停用/回滚/CI/打包）**全部 PASS**，但：
1. 发布链默认仍单 C++ 前端（翻默认的核心动作没做，留给用户批准）；
2. CLI `--asan` 在安装布局不可用（缺 `rt_asan.o`），meta 5/6；
3. **未在真 GitHub runner 实跑**（CI workflow 是 advisory / `continue-on-error: true`，本环境无 runner）；
4. 回退侧 stage0 沿用**编译期 rt.o 绝对路径**，跨机回退需同路径（169 §6 未接项，未改）。

## 7. G5 夜间证据 — GAP

`bash tools/nightly_selfhost.sh --quick --matrix --stage0 build/r74-switch-gate/pyadamas --root build/r74-switch-gate/sw --jobs 8`：

| 步 | 结果 | 耗时 |
|---|---|---|
| seed 构建（同 root 重建，sha 与 §2.1 相同） | `[PASS] selfhost-seed` | 121 s（负载） |
| 切换验收（quick：canonical 48 例 + e2e/io 12） | `[PASS] selfhost-verify` | 8 s |
| 回退矩阵/演练/P0（`--matrix`） | `[PASS] selfhost-matrix`：pa_accept=360 reject=320 link_fail=98 fallback=**32/32** p0=**13**（P0 基线 13） | 65 s |
| 总判定 | **verdict=pass，194 s**（结果 `result.json`） | — |

**G5 GAP**：只有 **1 次**本树实跑，判据要求**连续 ≥7 晚** seed 构建 + seed 闸门全绿、manifest sha 稳定、
无覆盖回退；且：nightly_t5 的自举 lane 默认 **关**（`NIGHTLY_SELFHOST=0`），CI 是 **advisory 非阻塞**，
**无真 runner 执行记录**。→ 「夜间证据」这一工程门尚未开始积累。

## 8. 默认翻转判定、精确剩余清单与人工批准项

### 8.1 G0–G5 总表

| 门 | 判据（162 §4） | 本树实测 | 判定 |
|---|---|---|---|
| **G0 构建面** | seed 可复现：同路径 cold build sha 稳定、P1==P2、stage2==stage3、manifest 完整 | 同路径两次重建 sha 相同；P1==P2 5,759,737 行；stage2==stage3；行为等价 16/16 | **PASS** |
| **G1 功能等价** | seed 作为被编译器的 T5 等价：canonical 572 + e2e/io + suite 抽样 | canonical 572/572、e2e/io 46/46、tests/run 775/778×2 档 **0 不一致** | **PASS**（产品面；p0_guard 工具红灯待同步） |
| **G2 覆盖** | pa 接受集 ⊇ C++ 接受集（M1 100% 或自动回退覆盖全部差异） | canonical 接受 **458/778=58.87%**、可运行 **360/778=46.27%**；wrapper 实际接管 -O0 **35.4%** / -O2 **22.6%**；需回退 418/778 | **GAP** |
| **G3 性能** | 12 基准 asm 同 stage0 -O2（契约）或 pa/C++ ≤1.10 | 生产 env **0/9**、契约 **3/12**；交付面 fib 1.12/mandelbrot 1.36；ungated matmul 2.90/nbody 4.66；nqueens SIGSEGV | **GAP** |
| **G4 CLI/发布** | build/run/check/deps 语义等价；双二进制包 + 回滚演练 | CLI accepted 24/24、rejected 3/3、meta 5/6；双前端包 9.4 M + drill 17.7 s PASS；**发布默认未翻**、无真 runner | **GAP（窄）** |
| **G5 夜间证据** | 连续 ≥7 晚 nightly seed 全绿 + sha 稳定 + 无覆盖回退 | 1 次 PASS（194 s）；nightly lane 默认关、CI advisory | **GAP**（未开始积累） |

### 8.2 精确剩余清单（翻默认前必须全部关闭或显式冻结）

**A. 正确性（硬门，不可冻结；对「带闸默认」是兜底成本，对「去闸/语义等价」是阻断）**
- [ ] **P0 13 例清零**（§4.3；3 SIGSEGV + 5 rc=1 + 5 静默错值）。本轮已实测带闸 wrapper **13/13 回退且输出 == stage0**（§4.3.1），
      所以它们**不是**「默认切换后必错」的阻断；阻断在于：不修就不能撤闸/降编译成本、不能宣称语义等价，且覆盖与 G3-compile 永久受损。
      优先级：SIGSEGV 3 例 > 未捕获异常 5 例 > 静默差异 5 例；其中 139/class_decorator 两例同族，可一起修。
- [ ] **nqueens 自举 -O2 SIGSEGV**（§5.2，rc=-11；wrapper 下回退）与 nqueens asm parity（1838 vs 2749 行）——G3-structural/去闸硬门。
- [ ] `mixed_list_nan_identity` 的 -O2 直编已 fail-closed（REJECT），确认这是**可接受的产品行为**（不再静默错值）后更新基线。

**B. 覆盖（硬门）**
- [ ] G2：320 拒绝 + 98 链接失败；头部桶 B99(39) / B04(32) / B13(28) / B14(20) / B07(18)。
- [ ] 模块链：矩阵口径 98 例 link_fail（工具层）与 wrapper 层 25 例已可跑的口径统一（避免 readiness 报告两套数字）。

**C. 性能（产品门）**
- [ ] **RA 移植**（线性扫描 + caller-saved）：目标 fib/mandelbrot 1.12/1.36 → ~1.0（168 估 4–8 h）。
- [ ] **VECT 移植**（benchmark 形状循环向量化）：matmul/nbody 2.90/4.66（spectral 引用 168 ≈2.97）→ ~1.0（168 估 16–32 h）。
- [ ] G3 四子门判据写死（168 §5.3），并把 nqueens 正确性作为 G3 一票否决。
- [ ] 编译期门控成本（引用 168：bench 2.31×、tests-run 中位 2.0×）——默翻后用户可感知，需缓存或降频。

**D. 工程/发布（工程门）**
- [ ] 发布默认翻双前端（§9 文件清单）——**需人工批准**；
- [ ] 安装/发布布局补 `rt_asan.o`（CLI meta 5/6 → 6/6）；
- [ ] 真 GitHub runner 上跑通 `selfhost.yml` + `release.yml`（一次性证据 + 耗时实测）；
- [ ] 跨机回退 rt.o 可移植性（接受限制 or 改 src，后者需另行批准）；
- [ ] `tools/selfhost_ci_baseline.json` 更新到 778 例 / 458 接受 / P0 13（翻转前再更新到 P0 0）；
- [ ] **`p0_guard` 工具/基线同步**（§3.2），让 T0 从红转绿；建议改为「wrapper == stage0 oracle（含用例 env）」而不是 wrapper==direct。

**E. 夜间证据（工程门）**
- [ ] nightly 自举 lane 默认开（`NIGHTLY_SELFHOST=1`）并连续 **≥7 晚**全绿、seed sha 稳定、覆盖不回退；
- [ ] CI lane 从 advisory 升 required（与 D 项的真 runner 一起做）。

**F. 文档/版本（需 lead/用户拍板）**
- [ ] `CHANGELOG`（AGENTS.md：只由 lead 写）与版本策略：版本仍由 stage0 `deps --json` 单一事实来源，
      manifest 记录 seed sha（避免「同版本不同 seed」不可追溯）；
- [ ] `README` / `docs/self-hosting.md` / 安装说明补「双前端 + 回退开关」；
- [ ] 本文件 + `docs/index.md` 入口。

### 8.3 所需人工批准项

| # | 批准项 | 为什么必须人工 | 建议 |
|---|---|---|---|
| 1 | **翻默认前端**（发布包 `bin/pyadamas` = 自举薄驱动，C++ 降为 `bin/pyadamas-stage0`） | 用户可见行为变更（实际自举接管仅 35.4%（-O0）/ 22.6%（-O2），其余回退；性能最差超阈） | **暂不批**；等 A/B/C 关闭 |
| 2 | **G3 子门口径**（asm/runtime/structural/compile；≤1.10 / ≤1.5×） | 决定「性能算不算达标」的判据，牵涉产品取舍 | R74 由 lead 拍板（168 §5.3 草案） |
| 3 | **P0 处置**：全部修完 vs 显式冻结清单 + 用户风险接受 | 带闸默认下 13/13 已被回退（本树实测），但「冻结」= 接受闸永久存在、编译成本与覆盖损失；直编/去闸场景仍是静默错值 | 建议**不冻结**，清零后再翻（或明确批准「带闸默认 + 永久回退成本」） |
| 4 | **nqueens SIGSEGV**（回退兜底 vs 修自举 -O2） | 正确性一票否决项；若接受回退，需要显式记录编译期成本 | 建议修（G3/C 项一部分） |
| 5 | **版本/CHANGELOG 策略** | AGENTS.md 规定 CHANGELOG 只由 lead 写、代理不改版本号 | lead 在翻转 PR 统一处理 |
| 6 | **跨机回退 rt.o 限制**（接受限制 vs 改 src） | 改 src 属编译器行为代码，超出本轮/本任务文件范围 | 先按「同路径可回退」发布并在文档标注 |

### 8.4 翻转步骤（批准后执行；每一步可独立回滚）

```bash
# 0) 前置：§8.2 A–F 全绿；G0/G1 复跑通过（§10.1/§10.2）
# 1) 工具/基线同步（§9.1 的 PR 清单）：p0_guard、ci baseline、nightly 默认、CI required
# 2) 构建 + 全量验收（在发布树）
bash tools/selfhost_switch.sh --stage0 build/<b>/pyadamas --root build/<b>/sw --build
bash tools/selfhost_switch.sh --root build/<b>/sw --verify --tests-run-target 0 --jobs 12
S=build/<b>/sw/artifacts
python3 tools/p0_guard.py check --stage0 build/<b>/pyadamas --seed $S/bin/pyadamas-selfhost --rt-o $S/bin/rt.o --opt 0
python3 tools/p0_guard.py check --stage0 build/<b>/pyadamas --seed $S/bin/pyadamas-selfhost --rt-o $S/bin/rt.o --opt 2
bash tools/ci_selfhost.sh --full --stage0 build/<b>/pyadamas --out build/<b>/ci-final --root build/<b>/ci-state
# 3) 双前端发布包 + 解包自检（新 cwd、不设环境变量）
bash tools/make_release.sh build/<b> --with-selfhost=build/<b>/sw/artifacts
# 4) 回滚演练（发布布局上）
bash tools/selfhost_rollback_drill.sh --root build/<b>/sw --no-build
# 5) 切默认（PR 合入后）：release/nightly/CI 三项同时生效；保留单 C++ 逃生开关
# 6) 观察：nightly 连续 ≥7 晚；任一晚 P0 升/覆盖降 → 触发回滚（§8.5）
```

### 8.5 回滚步骤（四层 + 包级，来自 164/169 已验证）

| 层 | 触发条件 | 动作 | 本树验证 |
|---|---|---|---|
| 1 运行时 | 单机/单次可疑产物 | `PYADAMAS_FORCE_STAGE0=1`（或 `PYADAMAS_SELFHOST=0`）直达 stage0 | drill layer1 PASS |
| 2 开关 | 发布后新问题，需整体停用 | `selfhost_switch.sh --disable`（删 current/env，默认回 C++） | drill layer2 PASS |
| 3 二进制 | 包内启动器必须换回 | 用包内 `bin/pyadamas-stage0`（或软链 `pyadamas -> pyadamas-stage0`） | drill layer3 PASS |
| 4 代码 | 撤回翻转提交 | `git revert` 翻转 PR（工具/发布默认改动无编译器行为副作用） | drill layer4 PASS |
| 包级 | 整个发布包不可用 | 重新发**单 C++ 前端包**（`make_release.sh` 不带 `--with-selfhost`） | §6.4 实跑 4.5 M 包 smoke OK |

## 9. 「默认翻转 PR 清单」（提案；本轮**不执行**）

### 9.1 需要改的文件

| 文件 | 现状 | 建议改动 | 验收 |
|---|---|---|---|
| `tools/make_release.sh` | `WITH_SELFHOST=0` 默认（单 C++ 前端 4.5 M） | 默认 `WITH_SELFHOST=1`；保留 `--no-selfhost` / `PYADAMAS_RELEASE_SELFHOST=0` 逃生 | 打双前端包 9.4 M + 解包自检（§6.4） |
| `tools/nightly_t5.sh` | `NIGHTLY_SELFHOST=0`（自举 lane 默认关） | 默认 `1`；`NIGHTLY_SELFHOST_MATRIX=1`；P0 用 `--strict-matrix` | 连跑 7 晚全绿（G5） |
| `.github/workflows/selfhost.yml` | job 级 `continue-on-error: true`（advisory） | 去掉 `continue-on-error`，加入 required checks | 真 runner 一次全绿 + 耗时实测 |
| `.github/workflows/release.yml` | seed 步骤 `continue-on-error: true`；包仍单 C++ | seed 步骤 blocking；release 用 `--with-selfhost` 打双前端 | 发布 job 全绿 + 包自检 |
| `tools/selfhost_ci_baseline.json` | 767 例 / 425 接受 / P0 17（R73 值） | `--update-baseline` 刷到 778 / 458（58.87%）/ P0 13；P0 清零后再刷 0 | `ci_selfhost.sh --full` 阈值 5/5 |
| `tools/p0_guard.py` | `direct_lane` 不带用例 env；`KNOWN_DIRECT_BAD` 未跟 R73 修复 | ① `direct_lane(..., env_extra)`；② wrapper 对比对象改为「带 env 的 stage0 oracle」；③ 基线删掉已 FIXED 的条目（-O0 4 个 / -O2 3 个）、把 2 个 type-tags 记为 PASS、`mixed -O2` 记为 REJECT/IMPROVED；④ REJECT/CC_FAIL 单列不判 FAIL | `check --opt 0` / `--opt 2` 均 11/11 |
| `tools/selfhost_switch.sh` / `selfhost_seed.sh` | 装配 artifacts 只复制 `rt.o` | 存在 `rt_asan.o` 时一并装配进 artifacts/发布包（`--asan` 可用）；若未构建 asan runtime → `--asan` 显式回退 stage0 | `selfhost_cli_e2e.py` meta 6/6 |
| `docs/self-hosting.md`、`README`、`docs/index.md` | 单前端说明 | 补「双前端 + 自动回退 + 四层回滚 + 闸的语义」 | `check_docs_links.py` 通过 |
| `CHANGELOG.md` / 版本 | 0.952，R73 由 lead 写 | **只由 lead 改**：新增「默认前端切换」条目 + 版本策略（stage0 单一事实来源 + manifest seed sha） | lead review |
| （可选）`tools/switch_readiness.sh` | 无聚合脚本 | 把 §10 的 G0–G5 命令串成一条只读复核脚本，供翻转 PR 前后各跑一次 | 脚本 `--dry-run` 输出计划与判定 |

> 注：任务描述中的「release/Makefile 默认前端」在本仓**不存在**；等价入口是 `tools/make_release.sh`
> （构建/打包全部由它驱动），本 PR 清单按实际文件给出。

### 9.2 验收脚本（翻转 PR 必跑）

```bash
# 构建
cmake -S . -B build/<b> -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/<b> -j8
export TMPDIR=$PWD/build/<b>/tmp

# G0
bash tools/selfhost_switch.sh --stage0 build/<b>/pyadamas --root build/<b>/sw --build
bash tools/bootstrap_fixedpoint2.sh --fixedpoint --stage0 build/<b>/pyadamas --no-cache

# G1
bash tools/selfhost_switch.sh --root build/<b>/sw --verify --tests-run-target 0 --jobs 12
S=build/<b>/sw/artifacts
python3 tools/p0_guard.py check --stage0 build/<b>/pyadamas --seed $S/bin/pyadamas-selfhost --rt-o $S/bin/rt.o --opt 0
python3 tools/p0_guard.py check --stage0 build/<b>/pyadamas --seed $S/bin/pyadamas-selfhost --rt-o $S/bin/rt.o --opt 2

# G2
python3 tools/selfhost_fallback_matrix.py matrix --stage0 build/<b>/pyadamas \
  --seed build/<b>/sw/artifacts/bin/pyadamas-selfhost --rt-o build/<b>/sw/artifacts/bin/rt.o \
  --jobs 16 --work build/<b>/fb
python3 tools/selfhost_fallback_matrix.py fallback --work build/<b>/fb --samples 48 --link-samples 16 --jobs 8
python3 tools/selfhost_fallback_matrix.py bugs --work build/<b>/fb

# G3
python3 tools/pa_o2_e2e.py bench --stage0 build/<b>/pyadamas --work build/<b>/pa-o2 --rounds 5 --no-callgrind
# 关键 A/B 见附录 A

# G4/G5
python3 tools/selfhost_cli_e2e.py --seed build/<b>/sw/artifacts/bin/pyadamas-selfhost \
  --stage0 build/<b>/pyadamas --json build/<b>/cli-e2e.json
bash tools/selfhost_rollback_drill.sh --root build/<b>/sw --no-build
bash tools/ci_selfhost.sh --full --stage0 build/<b>/pyadamas --out build/<b>/ci-final --root build/<b>/ci-state
bash tools/make_release.sh build/<b> --with-selfhost=build/<b>/sw/artifacts
bash tools/nightly_selfhost.sh --quick --matrix --stage0 build/<b>/pyadamas --root build/<b>/sw

# 文档闸
python3 tools/check_docs_links.py && python3 tools/check_doc_numbers.py
```

### 9.3 明确不做（本轮）
- 不翻任何默认（`make_release.sh` / nightly / CI workflow 一行未改）；
- 不改 `selfhost/**`、`src/**`、`runtime/**`（P0/RA/VECT/nqueens 修复都需要另开行为代码 PR）；
- 不改版本号、不写 CHANGELOG（lead 职责）；
- 不把 CI lane 升 required（要等真 runner 验证 + P0 清零）。

## 10. 复现命令（本树全部数字）

### 10.0 环境

```bash
git -C /src/luo-proj/pyadamas worktree add /src/luo-proj/.wt/r74-switch-gate -b r74-switch-gate edacbf0d
cd /src/luo-proj/.wt/r74-switch-gate
mkdir -p build/r74-switch-gate/tmp && export TMPDIR=$PWD/build/r74-switch-gate/tmp   # 必须磁盘卷
cmake -S . -B build/r74-switch-gate -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build/r74-switch-gate -j8
```

### 10.1 G0

```bash
# seed 构建（首次与 nightly 同 root 重建，比较 artifacts manifest 的 seed sha）
bash tools/selfhost_switch.sh --stage0 build/r74-switch-gate/pyadamas --root build/r74-switch-gate/sw --build
python3 -c "import json;print(json.load(open('build/r74-switch-gate/sw/artifacts/manifest.json'))['seed'])"
bash tools/nightly_selfhost.sh --quick --matrix --stage0 build/r74-switch-gate/pyadamas --root build/r74-switch-gate/sw

# fixed-point（冷跑；有缓存 ~1s）
bash tools/bootstrap_fixedpoint2.sh --fixedpoint --stage0 build/r74-switch-gate/pyadamas \
  --rt-o build/r74-switch-gate/rt.o --work build/r74-switch-gate/fp-work \
  --cache-dir build/r74-switch-gate/fp-cache --json build/r74-switch-gate/fp.json
```

### 10.2 G1

```bash
bash tools/selfhost_switch.sh --stage0 build/r74-switch-gate/pyadamas --root build/r74-switch-gate/sw \
  --verify --tests-run-target 0 --jobs 12
# → sw/verify.json：canonical 572/572、M4 569/572、e2e/io 46/46、tests/run 775/778×2

S=$PWD/build/r74-switch-gate/sw/artifacts
python3 tools/p0_guard.py check --stage0 build/r74-switch-gate/pyadamas \
  --seed $S/bin/pyadamas-selfhost --rt-o $S/bin/rt.o --opt 0   # 本树 9/11（见 §3.2）
python3 tools/p0_guard.py check --stage0 build/r74-switch-gate/pyadamas \
  --seed $S/bin/pyadamas-selfhost --rt-o $S/bin/rt.o --opt 2   # 本树 8/11（见 §3.2）

# P0 13 例经带闸 wrapper 的兜底（§4.3.1；期望 fallback=13/13、output_same=13/13）
for n in 139_class_decorator 204_list_buf_pool 239_p3_minor 261_is_none_msgs 263_p3_call_tag \
         283_simd 406_tuple_element_convert 46_simd_reduce 506_file_io class_decorator_name \
         deep_nest_destroy list_self_ref_rc optional_numeric_convert; do
  $S/bin/pyadamas build -O0 -o /tmp/$n.w tests/run/$n.py 2>/tmp/$n.err
  $S/bin/pyadamas-stage0 build -O0 -o /tmp/$n.s0 tests/run/$n.py 2>/dev/null
  /tmp/$n.w >/tmp/$n.w.out 2>/dev/null; /tmp/$n.s0 >/tmp/$n.s0.out 2>/dev/null
  echo "$n fallback=$(grep -c 自动回退 /tmp/$n.err) $(cmp -s /tmp/$n.w.out /tmp/$n.s0.out && echo SAME || echo DIFF)"
done
```

### 10.3 G2

```bash
S=$PWD/build/r74-switch-gate/sw/artifacts; W=build/r74-switch-gate/fb
python3 tools/selfhost_fallback_matrix.py matrix --stage0 build/r74-switch-gate/pyadamas \
  --seed $S/bin/pyadamas-selfhost --rt-o $S/bin/rt.o --jobs 16 --work $W
python3 tools/selfhost_fallback_matrix.py fallback --work $W --samples 48 --link-samples 16 --jobs 8
python3 tools/selfhost_fallback_matrix.py bugs --work $W
# → matrix.json summary：778/458/360/98/320/347/13；fallback.json：64/64；bugs.json：13
```

### 10.4 G3

```bash
S=$PWD/build/r74-switch-gate/sw/artifacts
# 12 基准 asm parity（契约 env；生产 env 另用 stage0 asm -O2 逐例 cmp，见 §5.1）
python3 tools/pa_o2_e2e.py bench --stage0 build/r74-switch-gate/pyadamas \
  --work build/r74-switch-gate/pa-o2 --rounds 5 --no-callgrind --hybrid
# → summary：o2_ir_eq=7、o2_asm_eq=3、output_same_all=true

# 生产 env parity（本树 0/9）：
for n in collatz fib mandelbrot fasta matmul nbody nqueens sieve spectral_norm; do
  build/r74-switch-gate/pyadamas asm -O2 -o /tmp/$n.st0.s bench/compare/$n.py
  $S/bin/pyadamas-selfhost canonical bench/compare/$n.py /tmp/$n.pa.s --opt-level=2
  cmp -s /tmp/$n.st0.s /tmp/$n.pa.s && echo "$n EQUAL" || echo "$n DIFF"
done

# 关键项 A/B（wrapper/seed/stage0）；脚本见附录 A
python3 build/r74-switch-gate/g3/probe.py   # 脚本内容即附录 A（写入 build/ 即可）
```

### 10.5 G4

```bash
S=$PWD/build/r74-switch-gate/sw/artifacts
python3 tools/selfhost_cli_e2e.py --seed $S/bin/pyadamas-selfhost \
  --stage0 build/r74-switch-gate/pyadamas --work build/r74-switch-gate/cli-e2e \
  --json build/r74-switch-gate/cli-e2e.json     # accepted 24/24、meta 5/6、divergences 1
bash tools/selfhost_rollback_drill.sh --root build/r74-switch-gate/sw \
  --stage0 build/r74-switch-gate/pyadamas --no-build --out build/r74-switch-gate/drill
bash tools/ci_selfhost.sh --stage0 build/r74-switch-gate/pyadamas --full \
  --out build/r74-switch-gate/ci-full --root build/r74-switch-gate/ci-full-state --jobs 8
bash tools/make_release.sh build/r74-switch-gate --with-selfhost=build/r74-switch-gate/sw/artifacts
bash tools/make_release.sh build/r74-switch-gate      # 对照：默认单 C++ 前端 4.5M
```

### 10.6 G5

```bash
bash tools/nightly_selfhost.sh --quick --matrix --stage0 build/r74-switch-gate/pyadamas \
  --root build/r74-switch-gate/sw --jobs 8
# → build/nightly/selfhost/latest/{lane.log,result.json}：verdict=pass、194s、p0=13
```

### 10.7 文档闸

```bash
python3 tools/check_docs_links.py
python3 tools/check_doc_numbers.py
```

## 11. 证据索引（本树 `build/`，不提交）

| 证据 | 路径（worktree 内） | 关键数字 |
|---|---|---|
| 首次 seed 构建 | `build/r74-switch-gate/build-switch.log` | L5 86,083 行；seed 22,371,248 B / `4d8c318d…`；75.8 s |
| artifacts manifest | `build/r74-switch-gate/sw/artifacts/manifest.json` | stage0 `a636d303…`；L5 `6c44244f…`；seed `4d8c318d…` |
| fixed-point（冷跑） | `build/r74-switch-gate/fp.json`、`build/r74-switch-gate/fixedpoint.log` | P1==P2 5,759,737 行；stage2==stage3；equiv 16/16 |
| 全量切换验收 | `build/r74-switch-gate/verify-full.json`、`verify-full2.log` | canonical 572/572；M4 569/572；e2e/io 46/46；tests/run 775/778×2 |
| p0_guard | `build/r74-switch-gate/p0guard.log` | -O0 9/11、-O2 8/11（工具/基线滞后） |
| P0 带闸兜底 | `build/r74-switch-gate/p0wrap/` | 13/13 自动回退、输出 13/13 == stage0 |
| 覆盖矩阵 | `build/r74-switch-gate/fb/{matrix,fallback,bugs}.json` | 778/458/360/98/320；fallback 64/64；P0 13 |
| G3 asm parity | `build/r74-switch-gate/pa-o2/results/bench.{json,md}` | o2_ir_eq 7、o2_asm_eq 3、output_same_all |
| G3 A/B（附录 A） | `build/r74-switch-gate/g3/ab.json`、`probe2.log` | fib 1.12/1.13、mandelbrot 1.36/1.34、matmul 2.90、nbody 4.66、nqueens SIGSEGV |
| CLI e2e | `build/r74-switch-gate/cli-e2e.json`、`cli-e2e.log` | accepted 24/24、rejected 3/3、meta 5/6、divergences 1 |
| 回滚演练 | `build/r74-switch-gate/drill/{drill.json,drill.txt}` | 17.7 s、10 层、60 断言 0 失败 |
| CI 全量 | `build/r74-switch-gate/ci-full/{manifest.json,ci.log,thresholds.json}` | 186 s、5/5 PASS、accept 58.87%、p0 13、包 9.4 M |
| nightly | `build/nightly/selfhost/latest/{lane.log,result.json}` | 194 s、p0 13、fallback 32/32 |
| 双前端包 | `dist/pyadamas-0.952-linux-x86_64.tar.gz`（双前端版本，9.4 M；默认版本 4.5 M） | smoke OK |

## 附录 A：G3 关键项 A/B 探针（本树实跑脚本，略去文档注释）

```python
#!/usr/bin/env python3
# wrapper/seed/stage0 三向 A/B；口径对齐 docs/arch/168 §7.2（pin-min、契约 env 参考、输出比 CPython）。
import glob, json, os, subprocess, sys
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, 'bench'))
import pinbench
ART = os.path.join(ROOT, 'build/r74-switch-gate/sw/artifacts')
OUT = os.path.join(ROOT, 'build/r74-switch-gate/g3/bin')
CASES = ['collatz', 'fib', 'mandelbrot', 'matmul', 'nbody', 'nqueens']
WRAP, SEED = ART + '/bin/pyadamas', ART + '/bin/pyadamas-selfhost'
ST0, RT, STD = ART + '/bin/pyadamas-stage0', ART + '/bin/rt.o', ART + '/stdlib'

def env(x=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith('PYADAMAS_')}
    e['PYADAMAS_STDLIB'] = STD; e['LC_ALL'] = 'C'
    if x: e.update(x)
    return e

def sh(c, x=None, t=300):
    return subprocess.run(c, capture_output=True, env=env(x), timeout=t, cwd=ROOT)

os.makedirs(OUT, exist_ok=True)
cpu = pinbench.pick_cpu('auto'); print('cpu', cpu, 'load', pinbench.loadavg(), flush=True)
rows = {}
for n in CASES:
    src = os.path.join(ROOT, 'bench/compare', n + '.py'); r = {}
    p = sh([WRAP, 'build', '-O2', '--rebuild', '-o', OUT + '/' + n + '.wrap', src])
    r['wrap_ok'] = p.returncode == 0; r['fallback'] = '自动回退' in p.stderr.decode('utf-8', 'replace')
    r['s2_ok'] = sh([ST0, 'build', '-O2', '--rebuild', '-o', OUT + '/' + n + '.s2', src]).returncode == 0
    p = sh([SEED, 'canonical', src, OUT + '/' + n + '.seed.s', '--opt-level=2'])
    seedok = p.returncode == 0
    if seedok:
        seedok = sh(['as', '--64', '-o', OUT + '/' + n + '.seed.o', OUT + '/' + n + '.seed.s']).returncode == 0
    if seedok:
        seedok = sh(['cc', '-O0', '-o', OUT + '/' + n + '.seed', OUT + '/' + n + '.seed.o', RT,
                     '-lm', '-lpthread', '-ldl']).returncode == 0
    r['seed_ok'] = seedok
    if seedok:
        rr = sh([OUT + '/' + n + '.seed'], t=60)
        r['seed_run_rc'] = rr.returncode; r['seed_run_sig'] = -rr.returncode if rr.returncode < 0 else None
    langs = {'s2': [OUT + '/' + n + '.s2']}
    if r['wrap_ok']: langs['wrap'] = [OUT + '/' + n + '.wrap']
    if seedok and r.get('seed_run_rc') == 0: langs['seed'] = [OUT + '/' + n + '.seed']
    try:
        m = pinbench.measure_case(n, langs, cpu, rounds=7)
        r['min_ms'] = {k: round(m['stats'][k]['min'] * 1000, 2) for k in langs}
        r['ratio'] = {k2: round(r['min_ms'][k2] / r['min_ms']['s2'], 3) for k2 in langs if k2 != 's2'}
        cp = sh(['python3', src])
        r['out_eq_cpython_wrap'] = sh([OUT + '/' + n + '.wrap']).stdout == cp.stdout if r['wrap_ok'] else None
    except Exception as ex:
        r['measure_error'] = str(ex)
    rows[n] = r; print(n, json.dumps(r, ensure_ascii=False), flush=True)
json.dump(rows, open(os.path.join(ROOT, 'build/r74-switch-gate/g3/ab.json'), 'w'), indent=1, ensure_ascii=False)
```

> 该脚本只读 `sw/artifacts`、`bench/compare`，产物写 `build/`；运行前 `export TMPDIR=$PWD/build/r74-switch-gate/tmp`。
