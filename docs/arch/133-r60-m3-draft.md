# 133 — R60 M3 -O2 fixed-point harness 草案：P1b/P2b 首测 + 阻断点（2026-12-12）

> 轨道：m3-harness（R60 并行轨）。基线：master `67e220a6`（M2 85.7%、canonical 513/513、fixedpoint PASS）。
> 工作树：`/src/luo-proj/.wt/p60-m3-harness`；**只新增 `tools/` 与 `docs/`，不改 selfhost / C++ / runtime**，
> stage0（`build/lead/pyadamas`）只读使用。本文全部数字来自本树一条命令（§7）：
> `python3 tools/bootstrap_o2_fixedpoint.py all --work /tmp/m3o2fix --det-full`（冷跑 616.2s，2026-12-12）。

## 0. 结论（先看这个）

1. **M3 harness 已可一键跑**：`tools/bootstrap_o2_fixedpoint.py`（新增，~1010 行）覆盖 12 项判据 G0–G11、
   输出 `state.json`/`o2fixedpoint.json`；本窗口冷跑 **616.2s ≈ 10.3 min**（两次 L5 -O2 发射占 65%）。
2. **生产链的 -O2 入口仍阻断（G0）**：生产 L5 二进制（stage0 -O2 编 L5 的 P1b）不解析 `--opt-level=2`/`-O2`
   （rc=2 unknown option）、`--emit-level=o2` rc=3 fail-closed；**没有静默吞参数**（R56 的旧问题已修）。
3. **full -O2 链（29/29 pass）发射 L5 被 1 个未建模 rt 调用阻断（G4）**：pass 管线本身跑通并产出 -O2 IR
   （22,982,481 B / 630,276 行，99.6s、12.7 GiB RSS），asm 发射在首个 `pa_dict_try_get` 处 fail-closed：
   `asm.py: error: unsupported call.rt: pa_dict_try_get`。根因不是一行注册：DictTryGet 是
   `(dict*, key, &out-slot) -> found` 的「运行时写帧槽」调用（C++ `call_inst.cpp:311-330` 特判 +
   `regalloc.cpp:517-521` 特判），而 canonical IR 文本不携带该 out-slot idx（§5 B2，估计 150–300 行 selfhost 改动）。
4. **M3 判据首次端到端全绿（safe 链，26/29 pass）**：用 harness 侧确定性 driver shim + 把 3 个 dict 融合槽
   置空（#11 dict_bump、#12/#15 dict_tryget；这三个槽的产物当前无法发射，§5 B2），得到可发射的 -O2 链：
   **G1/G3/G6/G7/G8/G9 全 PASS** — A1==A2（83,802,637 B asm 逐字节，4,077,705 行）、P2b==P3b
   （25,172,976 B 二进制逐字节，sha `896b261b…`）、行为等价 6/6 e2e + 6/6 check + tokens、全量 L5 双发射
   确定性 PASS、stage1 独立 cache 重建 sha 相同。**结论：M3 链结构成立，只差 full 链的 asm 建模。**
5. **M2@L5 参考指标很低（G5）**：full 链 pa -O2 IR **630,277 行** vs stage0 `ir -O2` **482,248 行**（+30.7%）；
   函数级逐字节相同 **258** 个（按 f 序号 258/2217 = **11.6%**；按同名函数 258/782 = **33.0%**）。
   **canonical 语料 85.7% 不能外推到 L5**（与文档 122 §4 B3 的 -O0 结论同向，这里是 -O2 口径新数据）。
   M3 fixed point **不依赖**该指标；M4/G8（跨实现 parity）依赖。
6. **跨实现二进制（G10 = 文档 122 的 G8/M4 门）预期 FAIL**：P1b_safe 16,436,176 B vs P2b 25,172,976 B
   （**+8,736,800 B / +53.2%**）。原因结构性：pa 侧 -O2 只有 **IR 管线**，asm 仍发 canonical（-O0 契约）形态；
   采样 asm 逐字节 **0/24**（即使 IR 逐字节相同的例也不等）。asm/backend -O2 建模属 M4 主体，不应放进 M3 门。
7. 两处 -O2 能力来自 **harness 侧文本 shim**（L5o2_full / L5o2_safe，+560/+529 B，锚点 fail-closed 校验），
   只用于量测判据结构；生产化需要 selfhost 改动（driver CLI + DictTryGet IR 模型/发声），本轮 scope 外（§5）。

## 1. 口径与命名（与 bfp2 的 P1/P2 区分）

| 名称 | 定义 | 本树实测 |
|---|---|---|
| stage0 | C++ -O2 编译器（只读使用） | `pyadamas 0.952`，10,690,968 B sha `f9388021…` |
| rt.o | stage0 运行期目标文件 | 1,808,584 B sha `6c15c874…` |
| L5 | `selfhost_splice.py gen` 的全编译器拼合件（生产 shape） | 61,331 行 / 2,333,250 B sha `eab4ed88…` |
| L5o2_full | L5 + harness driver shim（`--opt-level=2/1`、`--opt-strict`、`--opt-report` 解析） | 2,333,810 B（+560）sha `b5fe1a66…` |
| L5o2_safe | 同 full，另把 `PIPE_PA` 的 #11/#12/#15 三槽置空（可发射 -O2 链） | 2,333,779 B（+529）sha `04792c90…` |
| P1b | stage0 -O2 编 L5（生产二进制候选，= prodbin 的 `pa_bin`） | 16,431,992 B sha `5879d229…`，14.69s |
| P1b_full / P1b_safe | stage0 -O2 编 L5o2_full / L5o2_safe（两链的 P1b 参考） | 16,436,176 B，sha `dd2d465d…` / `79981556…`，14.48s / 15.05s |
| A1 | P1b_* 以 -O2 发射对应 L5o2_*（`.s` + `.s.ir`） | full：asm 失败、IR 22,982,481 B/630,276 行；safe：83,802,637 B/4,077,705 行 |
| P2b | `as+cc(A1 + rt.o)`，pa -O2 造出的编译器 | safe 链 25,172,976 B sha `896b261b…` |
| A2 | P2b 以 -O2 发射同一 L5o2_* | safe 链与 A1 逐字节相同（sha `dd116275…`） |
| P3b | `as+cc(A2 + rt.o)` | safe 链与 P2b 逐字节相同 |
| R2 | stage0 `ir/asm -O2` 同一 L5o2_*（契约 env = `STAGE0_CONTRACT_ENV`） | IR 17,641,472 B / 482,247 行 sha `d8b4decc…`，6.35s |

两个 shim 都只做**确定性文本替换**（对 `args` 解析块与 `PIPE_PA` 两行做精确锚点替换，锚点计数 ≠1 即
`SystemExit`，不做静默降级）；替换后 shim 的 sha 进缓存/指纹。

## 2. 判据（`summary` 输出；G0–G11）

| # | 判据 | 口径 | 本树状态 |
|---|---|---|---|
| G0 | 生产 CLI 的 -O2 入口 | P1b 接受 `--opt-level=2` 且产物可用 | **BLOCKED**（rc=2/3，fail-closed） |
| G1 | harness driver shim 能力 | L5o2_full/safe 在小用例上 -O2 发射成功 | **PASS**（passes=29/26） |
| G2 | stage1 构建可复现 | 同源同路径、独立 cache 重建 sha 相同 | **PASS** |
| G3 | -O2 发射可复现 | 同输入两次发射逐字节相同（全量 L5） | **PASS**（`--det-full`） |
| G4 | full -O2 链可发射 L5 | 29/29 pass 的 asm 发射成功 | **BLOCKED**（`pa_dict_try_get`） |
| G5 | M2@L5：IR 与 stage0 -O2 函数级一致率 | 参考指标（非 M3 判据） | **INFO** 258/782（33.0%；f 序号口径 258/2217=11.6%） |
| G6 | safe 链 A1 发射成功 | 26/29 pass 可发射 | **PASS** |
| G7 | **A1 == A2**（M3 主判据） | asm 逐字节（两代编译器同源同链） | **PASS** |
| G8 | **P2b == P3b**（M3 次判据） | 固定 as/cc 中间路径后二进制逐字节 | **PASS** |
| G9 | 行为等价 | P2b vs P1b_safe：e2e asm/check/tokens 一致 | **PASS** 6/6+6/6 |
| G10 | 强判据 P1b_safe == P2b | 跨实现二进制（= 122 G8 / M4 门） | **FAIL**（预期；+53.2%） |
| G11 | full -O2 链 fixed point | 待 G4 解除 | **BLOCKED** |

`verdict`（本树）：`DRAFT-PARTIAL（safe 链（26/29 pass）fixed point PASS；full -O2 链阻断：
rc=2 asm.py: error: unsupported call.rt: pa_dict_try_get）`。

## 3. harness 实现要点

- **命令**：`python3 tools/bootstrap_o2_fixedpoint.py all --work DIR [--det-full]`；阶段子命令 `gen|build|caps|
  sample|emit_full|refs|parity|emit_safe|relink|det_full|equiv|summary`（`relink` 可对既有 A1/A2 asm 用固定
  路径重链、不重发射）。每个阶段 wrap + 保存 `state.json`，失败不丢已得数据。
- **链接确定性契约（关键）**：`as` 会把**输入 .s 的路径**写进目标文件（实测同内容不同路径 -> `.o`/二进制不同，
  与 asm 内容无关）。因此 P2b/P3b 都先拷到固定 `<work>/gen/link_fixed/input.s`、用固定 `prog.o` 再 as+cc；
  固定路径后 P2b==P3b 稳定成立（本树 sha 同为 `896b261b…`）。bfp2 的「固定中间路径」契约需按此口径执行。
- **清理/配额**：全量 L5 asm 单份 83.8 MB，默认在比较后删除大产物（`--keep-artifacts` 保留）；stage0 build
  cache 每轮清空；本树首跑曾遇共享 /tmp `EDQUOT`（多代理并行），清理后复跑正常（616.2s、峰值约 0.6 GB）。
- **全量双发射确定性（`--det-full`）**：在 safe 链 A1 之后再发射一次（121.94s），sha 相同。

## 4. 首次实测数据（本树，自上而下全部来自同一次 `all --det-full`）

### 4.1 构建与确定性（G2）

| 项 | 值 |
|---|---|
| P1b 构建 | 14,687 ms，RSS 753,356 kB |
| P1b_full / P1b_safe 构建 | 14,477 / 15,045 ms，RSS ~752,600 kB |
| 独立 cache 重建 P1b_safe | sha 相同（`7998155603e71cee…`）=> **G2 PASS** |
| build phase 墙钟 | 58,995 ms（4 次构建，含重建） |

### 4.2 CLI/能力探测（G0/G1）

| 探针 | rc | 产物 | stderr 首行 |
|---|---|---|---|
| 生产 `canonical ... --opt-level=2` | 2 | 无 | `unknown option: --opt-level=2` |
| 生产旧式 `--mode=canonical --opt-level=2` | 2 | 无 | `unknown option: --opt-level=2` |
| 生产 `canonical ... -O2` | 2 | 无 | `unknown option: -O2` |
| 生产 `canonical ... --emit-level=o2` | 3 | 无 | `pa: --emit-level=o2 not ready (M2: pa -O2 pipeline absent; ...)` |
| 生产 `--emit-level=o0` | 0 | 10,536 B | - |
| shim full `--opt-level=2` | 0 | 12,222 B | `opt=pipe passes=29 changed_funcs=10` |
| shim safe `--opt-level=2` | 0 | 12,222 B | `opt=pipe passes=26 changed_funcs=10` |

小用例 = `tests/selfhost/asm_cases/while_sum.py`。小用例上 shim full -O2 asm 与 stage0 `asm -O2` 不相等、
IR 也不相等（while_sum 属于 M2 未命中的例）；shim 同输入双发射 sha 相同（G3 小口径）。

### 4.3 full -O2 链：阻断点（G4）与 M2@L5（G5）

- A1_full：pass 管线跑完（29 pass），写出 -O2 IR **22,982,481 B / 630,276 行**（sha `0db5ab33…`），
  随后 asm 发射 rc=2：`asm.py: error: unsupported call.rt: pa_dict_try_get`；墙钟 105.5s、RSS 13,283,108 kB。
- R2_full.ir（stage0 `ir -O2` 同一 L5o2_full + 契约 env）：17,641,472 B / 482,247 行（sha `d8b4decc…`），6.35s。
- 逐行比较：首差在第 1 行（globals 段），全文件不等；函数级（按同名配对）**258/782 逐字节相同（33.0%）**；
  按 f 序号配对覆盖 2217 个函数、同样 258 个逐字节相同（**11.6%**）；首差样本：
  - `f0 __pa_main`：globals 编号偏移 1（`load.global g2135` vs `g2136`）——全局池/顺序差；
  - `BBlk___init___763`：`list.new{} ; list[Rec]` vs `list[unknown]`——lower 元素类型推断差；
  - `Block___init___473`：`field.get %9+16` vs `+24`——类字段布局偏移差；
  - `Checker_assign_name_421`：pa 侧的 `slots:` 多出若干带类型槽（421 行 vs 293 行）——slot 定型/代码形状差。
- **读法**：这与文档 122 §4 B3（-O0 下 L5 跨实现 parity 不成立）同向且更量化；canonical 85.7% 只说明
  「小语料 IR pass 复刻率」，**不能**外推为「编译器源自身 parity」。M3 自洽判据不受影响（见 4.4）。

### 4.4 safe 链（26/29 pass）：fixed point 全绿（G6–G9）

| 项 | A1_safe | A2_safe |
|---|---|---|
| 发射 rc / ok | 0 / True | 0 / True |
| 墙钟 / RSS | 112.31 s / 13,415,468 kB | 144.06 s / 13,416,752 kB |
| asm | 83,802,637 B / 4,077,705 行 sha `dd116275…` | 同左（逐字节相同） |
| IR | 22,982,600 B / 630,279 行 sha `bb6e7851…` | 同左 |
| 管线报告 | passes=26 changed_funcs=14,099 | 同左 |

- **G7 PASS**：A1==A2 逐字节相同（说明两代编译器同源同链，-O2 发射确定性且 P2b 语义未漂移）。
- **G8 PASS**：P2b==P3b（25,172,976 B，sha `896b261b…`；固定路径链；as 19.14s + cc 0.40s）。
- **G9 PASS**：P2b vs P1b_safe 的 e2e 产物 6/6 逐字节相同（arith_basic/arith_neg/augassign/
  bool_print/control_if/control_while）、`check` 输出 6/6 相同（tests/run 01_basics…06_operators）、tokens 相同。
- 管线报告含 `pipe_gap slots=6: #11=fuse_dict_bump #12=fuse_dict_tryget #15=fuse_dict_tryget#2
  #21=dedup_block_loads #22=cse#2 #23=thread_jump_blocks`（前三个是 safe shim 主动置空，后三个是 C++
  默认关的 loop_opt 槽——与 R59 的 34 槽口径一致）。

### 4.5 强判据缺口（G10）与产物体积

- P1b_safe 16,436,176 B（sha `79981556…`） vs P2b 25,172,976 B（sha `896b261b…`）：**+8,736,800 B / +53.2%**。
- 解释：pa -O2 产物 = `-O2 IR 管线 + canonical（-O0 契约）asm 发射`；stage0 -O2 产物多一层 backend -O2
  （RA/内联后置等）。因此 P1b==P2b 二进制相等是 M4 门；本轨把它单列 G10（预期 FAIL），不进 M3 判据。
- 采样 M2 的 asm 口径 **0/24**（IR 20/24=83.3%）也是同一结构性原因：**不要把 doc 122 的 G7（asm parity）
  放进 M3 门**，否则永远假红；M3 只判两代自洽（G7/G8）。

### 4.6 成本（本窗口，load 未逐条记录，只作同轮对照）

| 阶段 | 墙钟 |
|---|---|
| gen（splice L5 + 两 shim） | 18.47 s |
| build（4 次 stage0 -O2 构建） | 59.00 s |
| caps + sample（24 例 M2 抽样） | 1.13 s |
| emit_full（失败链，到 asm 首错） | 105.64 s（RSS 12.7 GiB） |
| refs（stage0 ir -O2 L5） | 6.49 s |
| parity | 0.54 s |
| emit_safe（A1 + P2b + A2 + P3b） | 301.72 s（RSS 12.8 GiB/次发射） |
| det_full（全量双发射） | 122.72 s |
| equiv | 0.44 s |
| **合计** | **616.2 s ≈ 10.3 min** |

## 5. 阻断点清单与修法建议

### B1. 生产 L5 driver 无 -O2 入口（G0）
- 现象：`P1b canonical <src> <out> --opt-level=2` rc=2 `unknown option`；`--emit-level=o2` rc=3；旧式 CLI 同样 rc=2。
- 影响：M3 生产链无法启动 -O2 发射，只能用 harness shim 量测。
- 修法（selfhost 侧，本轨 scope 外）：`selfhost/pa_compiler.py` 的 driver/`emit_level_gate` 增加 `--opt-level=2`
  解析（设 `OPT_CFG[0]="pipe"`）+ 未知参数继续 fail-closed；同步 `tools/selfhost_splice.py` 的 full driver 模板。
  注意：改 splice 驱动会进 T4 口径，需与 bfp2 一起回归。

### B2. full -O2 链的 asm 发射器未建模 `pa_dict_try_get`（G4）
- 现象：630,276 行 -O2 IR 中仅 1 处 `%29 = call.rt pa_dict_try_get(%28, %27)`（`# ----` 函数体内），
  但 asm 发射器在**第一个**未注册 rt 处整体 fail-closed（rc=2、无 asm），83.8 MB asm 一个字节都不产出。
- 根因：DictTryGet 不是普通 ABI 调用——签名 `(dict*, i64 key, i64* out) -> i64 found`，第 3 实参是
  「值出口槽」指针，C++ 侧有专门编组（`src/backend/call_inst.cpp:311-330`：运行时把值写进**帧槽**而不是
  返回值）+ 寄存器分配特判（`src/backend/regalloc.cpp:517-521`：提升后写槽语义）。而 canonical IR 文本
  **不携带该 out-slot idx**（与 MakeList imm / has_handlers 同类「IR dump 不携带、靠进程内交接」问题），
  pa 侧 `selfhost/opt_dict.py` 文件头也标注了该 M2 [7] 已知缺口。
- 修法（selfhost 侧）：IR 文本扩展携带 DictTryGet 的 idx（或复用 ir_optmeta/侧信道交接）+ `asm_emit`
  特殊编组（2 实参 + 帧槽地址进第 3 参、写回、found 进 dst）+ `asm_analysis` 的槽活性/regalloc 口径；
  单 pass oracle 用 C++ `PYADAMAS_OPT_ORACLE` 受控链对拍。估计 150–300 行 + oracle。
- 修完后先跑 `all`，重点看 full 链 G7/G8（自洽）——**不要求** G5/G10 变绿（见 B3/B5）。

### B3. M2@L5 IR 差异（G5，258/782 或 258/2217）
- 类别：globals 池顺序/编号（g2135 vs g2136）、slot 类型推断（多出 Tok/bool 槽）、类字段布局 offset（+16 vs +24）、
  list 元素类型 `list[Rec]` vs `list[unknown]`、函数名后缀/编号（pymod 族顺序漂移）。
- 归属：M2 的「语料扩展」与 M4/G8 backlog（文档 122 §4 B3 的 -O2 版），**不是 M3 fixed-point 前置**。

### B4. pa -O2 无 asm 级 parity（采样 0/24）
- 结构性：pa 只有 IR -O2 管线，asm 发射是 canonical（-O0 契约）形态；即使 IR 逐字节相同，asm 也不等 stage0 -O2。
- 建议：M3 门只判两代自洽；doc 122 的 G7（asm parity）与 G10 一起归 M4。

### B5. 跨实现二进制差 +53.2%（G10）
- 生产二进制（P1b，16.43 MB）vs pa -O2 自举产物（P2b，25.17 MB）：pa 侧代码质量（asm 形态/体积）差一代 backend。
- 归属：M4（backend -O2 建模/RA）主体；M3 只验收「可复现、自洽、行为等价」。

### B6. 资源与配额
- full -O2 发射 RSS 12.7–12.8 GiB、100–144 s/次，L5 asm 单份 83.8 MB；safe 链 3 次发射。
- 共享 /tmp 下多代理并行会 `EDQUOT`（本轨首跑踩到一次）；harness 默认删大产物，建议门禁缓存 L5/shim 指纹
  且只在 T5/批末跑（见 §6）。

## 6. M3 门设计建议（草案）

1. **判据集合**：G2（构建确定性）+ G3（发射确定性）+ G6（可发射）+ G7（A1==A2）+ G8（P2b==P3b）+
   G9（行为等价）+ CLI fail-closed（G0 的一部分）；G5/G10 单列 M4 参考，G4 未解除时整门按
   `--expect-not-ready`（BLOCKED，打印原因但不假绿/不假红；参照 bfp2 R40 先例）。
2. **口径必须声明**：safe 链 26/29 pass ≠ full -O2（缺 #11/#12/#15 dict 融合）。full 链 G4 解除前，
   M3 门只能宣称「链结构 + 自洽判据成立」，不能宣称「full -O2 fixed point」。
3. **缓存键**：L5 sha + shim sha（2 个）+ stage0 sha + rt.o sha + `PIPE_CPP/PIPE_PA/PIPE_GATE` 指纹 +
   固定 work 绝对路径（源路径进产物，bfp2 同契约）。
4. **成本/接线**：冷跑 ~10.3 min（两次全量发射）；同指纹命中可缓存结论。建议只在 T5 或 selfhost/opt
   改动批末触发，日常 `--merge` 不触发（避免 10 min 级成本进日常）。
5. **行为等价抽样**：本轨 6 e2e + 6 tests/run + tokens（本轮按「不做全量」约束）；门禁可用
   `--equiv N` 扩到全量 e2e（36）——注意 e2e 的 canonical 接受率并非 100%，判据是「两代产物一致」而非
   「全部接受」。

## 7. 复现

```bash
git -C /src/luo-proj/pyadamas worktree add -b p60-m3-harness /src/luo-proj/.wt/p60-m3-harness 67e220a6
cd /src/luo-proj/.wt/p60-m3-harness
python3 tools/bootstrap_o2_fixedpoint.py all --work /tmp/m3-o2-fixedpoint --det-full
# 结果：<work>/results/state.json 与 o2fixedpoint.json（criteria/verdict/全部数值）
# 单阶段排查：gen|build|caps|sample|emit_full|refs|parity|emit_safe|relink|det_full|equiv|summary
```

- stage0 默认 `build/lead/pyadamas`（worktree 内无 build 时回退主仓库同路径）；`--stage0`/`--rt-o` 可覆盖。
- `--work` 用固定绝对路径（源路径进产物）；同轮复跑会复用已有 L5（`--force` 强制重生成）。
- 产物（不提交）：`<work>/bin/{P1b,P1b_full,P1b_safe,P2b_safe,P3b_safe}`、`gen/`、`refs/`、`results/*.json`。

## 8. 交付物 / 未验证 / 风险

**交付物**
- `tools/bootstrap_o2_fixedpoint.py`（新增，~1010 行）：G0–G11 判据、阶段子命令、JSON、SHA/墙钟/RSS、
  固定路径链接契约、shim 生成（锚点 fail-closed）、大产物清理；
- 本文；`tools/README.md` 与 `docs/index.md` 各一条入口。

**未验证**
- full -O2 链 fixed point（待 B2；safe 链是 26/29 pass 口径）；
- 行为等价未跑全量 e2e/基准（本轮约束；口径已留 `--equiv N`）；
- 跨机器/跨 as+cc 工具链；shim 之外的 CLI 入口（生产 driver 改动）；
- 未跑闸门（本轮只做目标链路；lead 批次末统一 T0/固定点）。

**风险**
- 「safe 链绿」容易被误读为 full -O2 完成：文档/报告必须带 26/29 与 G4 状态；
- 固定路径链接契约是二进制判据的前提（as 输入路径进 .o），换工具链需重验；
- L5 规模随 R59 增长（61,331 行 vs 122 文档的 39,921 行，+53.7%），绝对墙钟/体积只用于同轮比较。
