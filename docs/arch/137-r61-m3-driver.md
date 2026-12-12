# 137 — R61 M3 打通：生产 -O2 driver 入口（B1）+ full -O2 链 fixed point（2026-12-12）

> 轨道：R61 m3-driver。基线 master `a38d6614`（R60 末，全绿）。worktree `/src/luo-proj/.wt/r61-m3-driver`。
> 本轨改 **tools/ 两个文件 + docs/**：`tools/selfhost_splice.py`（L5 生产 driver 的 -O2 入口）与
> `tools/bootstrap_o2_fixedpoint.py`（M3 harness v2：full 链 fixed point 判据）。**不改 selfhost / C++ /
> runtime**（因此 selfhost 拆分指纹无需变更）。全部数字来自本树一条命令（§6）：
> `python3 tools/bootstrap_o2_fixedpoint.py all --work <abs-work> --stage0 build/r61/pyadamas --det-full`
> （2026-12-12 19:33–19:47，共享机 load≈7–9；wall 只作同窗口对照）。

## 0. 结论（先看这个）

1. **B1 已打通（G0 PASS）**：`tools/selfhost_splice.py` 的 full driver 增加 `scan_emit_flags`：
   解析 `--opt-level=1|2` / `--opt-report` / `--opt-strict`（复用 `opt_pipe.opt_cli_parse`），
   `ir`/`canonical`/`native` 三个探针模式与旧式 CLI 回退路径全部接入；未知参数仍 rc=2、
   `--emit-level=o2` 仍按 R57 契约 rc=3 fail-closed。基线生产 L5（stage0 -O2 编 L5）对
   `--opt-level=2` rc=2 `unknown option`，修复后 **rc=0、passes=30**；R57 契约工具 **13/13 PASS**。
2. **B2 在 R61 基线已不存在**（R60 m2-dictasm 修复）：本轨基线实测 full -O2 链经 R60 harness 文本 shim
   可发射（asm **94,038,284B**，114.19s）；因此 R61 唯一入口阻塞就是 B1。
3. **M3 full -O2 链 fixed point 首次全绿（verdict = `M3-VERIFIED`）**：生产入口、30 pass、
   `A1_full == A2_full`（asm **94,048,153B / 4,564,020 行**逐字节）、`P2b_full == P3b_full`
   （二进制 **28,080,344B** sha `53690dd9…`）、全量 L5 双发射确定性 PASS、行为等价 e2e 6/6 +
   check 6/6 + tokens、stage1 构建可复现。判据 **G0/G1/G2/G3/G4/G7/G8/G9/G11 PASS**、
   G6（safe 控制链）PASS；G5 INFO、G10 预期 FAIL（M4 门）。
4. **safe 控制链不回归（G6 PASS）**：只清 3 个 dict 融合槽（#11/#12/#15，30→27 pass）的对照链
   A1==A2（94,048,664B）、P2b==P3b（28,080,360B）。R60 的「26/29 pass」口径在 R61 为 **27/30**
   （R60 m2-jump 补入 #23 thread_jump_blocks，见 doc 133 §5 口径修正）。
5. **零回归**：默认 -O0 路径在 12 个 asm_cases 上 asm+IR 与基线**逐字节相同**、18 个前端模式
   （tokens/ast/check × 6 e2e）输出相同；`bash tools/checkall.sh --merge` **全部通过**
   （T0 + T4-FIXPOINT，TOTAL 3:35.53）。
6. **负结论（不改口径）**：G10 跨实现二进制仍 FAIL（P1b 18,072,104B vs P2b_full 28,080,344B，
   **+55.4%**，= M4 门）；G5 M2@L5 IR 函数级逐字节 **263/793（33.2%）**、pa IR 行数比 stage0
   **+32.5%**，canonical 语料 91.7% 不能外推到「编译器源自身」；asm 级 -O2 parity 仍 0/24（采样）。
   M3 只验证「两代自洽不动点」，不验证与 C++ -O2 产物逐字节相同。

## 1. 口径与命名

| 名称 | 定义 | 本树实测 |
|---|---|---|
| stage0 | C++ -O2 编译器（worktree `build/r61/pyadamas`，只读使用） | `pyadamas 0.952`，10,690,968B |
| rt.o | stage0 运行期目标文件 | 1,808,584B |
| L5 | `tools/selfhost_splice.py gen` 的全编译器拼合件（生产 shape，含 -O2 driver 入口） | **67,724 行 / 2,610,913B** sha256 `efdd7a79…` |
| L5_safe | 同 L5，`PIPE_PA` 的 #11 dict_bump / #12+#15 dict_tryget 三槽置空（27 pass 控制链） | 2,610,882B（−31B）sha256 `ca411c31…` |
| P1b | stage0 `build -O2` L5（生产二进制候选） | **18,072,104B** sha256 `54ce8928…`，构建 18,265ms |
| P1b_safe | stage0 `build -O2` L5_safe | 18,072,120B sha256 `809bde24…`，17,437ms |
| A1_full | P1b 以 `--opt-level=2` 发射 L5（full 30 pass） | asm **94,048,153B / 4,564,020 行**、IR 25,779,485B / 706,314 行，113.0s / RSS 14,885,048kB |
| P2b_full | `as+cc(A1_full + rt.o)`（pa -O2 造出的编译器） | **28,080,344B** sha256 `53690dd9…` |
| A2_full | P2b_full 以 -O2 再发射同一 L5 | 与 A1_full 逐字节相同，129.38s |
| P3b_full | `as+cc(A2_full + rt.o)` | 28,080,344B sha256 `53690dd9…`（与 P2b 相同） |
| A1/A2/P2b/P3b_safe | safe 控制链同结构（27 pass） | asm 94,048,664B；二进制 28,080,360B sha `34d27c00…` |
| R2 | stage0 `ir -O2` 同一 L5（契约 env） | 19,513,538B / 532,959 行（G5 参考） |

链接判据用固定 as/cc 中间路径（`as` 会把输入 .s 路径写进 .o，路径不同 ⇒ 二进制不同；R60 契约沿用）。

## 2. B1：生产 L5 driver 的 -O2 入口（tools/selfhost_splice.py）

### 2.1 根因

`selfhost/pa_compiler.py` 的 `main` 自 R56 起已通过 `opt_pipe.opt_cli_parse` 支持 `--opt-level=1|2`，
但 **L5 拼合件的 driver 是 `tools/selfhost_splice.py` 里的文本模板**（`DRIVERS["full"]`），它只解析
`--stats` / `--mode=*` / `--emit-level=o0|o2`，多余参数一律 rc=2。于是 stage0 -O2 编出的生产二进制
（P1b）不认识 -O2 入口：M3 只能依赖 R60 harness 的文本 shim（L5o2_full/safe，+560/+529B）才能做 -O2。

### 2.2 修法（只在 tools/，不动 selfhost 拆分）

- full driver 新增 `scan_emit_flags(args, start)`（模板函数，紧跟 compiler 段、main 之前）：
  `--emit-level=o0` pass；`--emit-level=o2` 维持 R57 契约 rc=3 `not ready`；其它 `--emit-level=*` rc=2；
  `--opt-level/--opt-report/--opt-strict/--opt=…` 委托 `opt_cli_parse`（拼合件里是裸名）；其余 rc=2。
- `ir` / `canonical` / `native` 三个探针模式把原来的 `emit_level_gate` 调用换成 `scan_emit_flags`；
  旧式 CLI 回退解析的 elif 链也插入 `opt_cli_parse` 分支；usage 字符串补全。
- **不选**改 `selfhost/pa_compiler.py` 的 `emit_level_gate`：那会改 selfhost 拆分段、触发
  `selfhost_split_check.py` 的 POST_SPLIT_EDITS 指纹更新与五组 T4 门；B1 只需改生成式 driver。
- 语义边界：生产 -O2 入口 = **`--opt-level=2`**（与 M2/manifest pa 同口径）；`-O2` 短式**仍 rc=2**
  （未知参数 fail-closed，不静默吞）；`--emit-level=o2` 保留 R57 fail-closed 契约（`--emit-level` 档位的
  切换是独立决策，需要同步 `tools/selfhost_o2_contract_check.py` 与 doc 126）。

### 2.3 前后对照（同一 worktree、同一 stage0；`caps` 阶段，small case = while_sum.py）

| 探针 | R61 基线（a38d6614） | 本轨（修复后） |
|---|---|---|
| P1b `canonical src out --opt-level=2` | **rc=2 `unknown option: --opt-level=2`** | **rc=0，passes=30 changed_funcs=10** |
| P1b 旧式 `src out --mode=canonical --opt-level=2` | rc=2 | rc=0 |
| P1b `-O2` | rc=2 `unknown option: -O2` | rc=2（不变，fail-closed） |
| P1b `--emit-level=o2` | rc=3 `not ready` | rc=3（R57 契约不变） |
| P1b `--frobnicate` | rc=2 | rc=2（不变） |
| P1b `--emit-level=o0` / 无 flag | rc=0 且与基线逐字节相同 | rc=0 且逐字节相同 |
| full 链 A1 发射 | 仅能经 R60 harness shim：rc=0 / 94,038,284B / 114.19s | 生产入口直接：rc=0 / **94,048,153B** / 113.0s |
| R57 CLI 契约（`selfhost_o2_contract_check.py`，13 项） | 不适用（-O2 入口不存在） | **13/13 PASS** |

最小复现（B1）：

```bash
S0=$PWD/build/r61/pyadamas; W=/tmp/m3o2
python3 tools/selfhost_splice.py gen --work $W
$S0 build -O2 -o $W/pa $W/amal/L5_full.py
$W/pa canonical tests/selfhost/asm_cases/while_sum.py /tmp/ws.s --opt-level=2
# 基线 a38d6614：rc=2，stderr = unknown option: --opt-level=2
# 本轨：        rc=0，stderr = opt=pipe passes=30 changed_funcs=10
```

## 3. harness v2：full -O2 链 fixed point 判据（tools/bootstrap_o2_fixedpoint.py）

R60 harness 的判据只覆盖「full 链 A1 发射」（G4）与「safe 链 A1==A2/P2b==P3b」（G7/G8）；
G11 在 G4 未过时是占位。R61 改为：

1. **去掉 harness 文本 shim**：L5 直接用生产 driver（`gen` 阶段校验 `scan_emit_flags` 与
   `opt_cli_parse` 分派存在，缺失即 fail-closed，防止旧 L5 假绿）；`L5_safe` 只做 PIPE 3 槽替换，
   作为 safe 控制链。
2. **`emit_full` 阶段升级为完整 full 链 fixed point**：A1_full → link → P2b_full → A2_full → link →
   P3b_full，并计算 `fixedpoint_asm` / `fixedpoint_bin` / `strong_bin`；`det_full` 改为 full 链重发射
   A1_full_re。
3. **判据重排（G0–G11）**：G0 生产 -O2 入口（含 fail-closed 契约）、G1 生产 driver 能力、
   G4 full 30 pass 发射、G7 A1_full==A2_full（主判据）、G8 P2b_full==P3b_full、G9 行为等价
   （P2b_full vs P1b）、G11 full 链 fixed point 汇总；G6 = safe 控制链（27 pass）可发射且不动点；
   schema 升为 `r61-m3-o2-fixedpoint/2`。
4. `summary` 的 verdict：full 链全绿 = `M3-VERIFIED`（G10 单列 M4 门）。

## 4. 实测：M3 full -O2 链 fixed point（一条命令：`all --det-full`）

### 4.1 判据总表（本树一次运行）

| # | 判据 | 状态 | 实测 |
|---|---|---|---|
| G0 | 生产 CLI -O2 入口 | **PASS** | `--opt-level=2` rc=0 passes=30；`--emit-level=o2` rc=3 not ready、未知参数 rc=2 |
| G1 | 生产 driver -O2 能力（L5/L5_safe） | **PASS** | 小用例 -O2 发射 rc=0/0，passes=30/27 |
| G2 | stage1 构建可复现 | **PASS** | 独立 cache 重建 P1b sha 相同（`54ce8928…`，15,907ms） |
| G3 | L5 -O2 发射可复现 | **PASS** | 全量 L5 双发射 A1_full vs A1_full_re sha 相同（94,048,153B，136.98s） |
| G4 | full -O2 链可发射 L5 | **PASS** | rc=0、passes=30、asm 94,048,153B、113.0s |
| G5 | M2@L5 IR 函数级一致率（参考） | INFO | **263/793（33.2%）**；行 706,315 vs 532,960 |
| G6 | safe 控制链（27 pass）可发射且 fixed point | **PASS** | A1==A2（94,048,664B）、P2b==P3b（28,080,360B） |
| G7 | **A1_full == A2_full**（asm 逐字节，M3 主判据） | **PASS** | 94,048,153B / 4,564,020 行逐字节相同 |
| G8 | **P2b_full == P3b_full**（二进制逐字节） | **PASS** | 28,080,344B sha `53690dd9…` 相同 |
| G9 | 行为等价（P2b_full vs P1b） | **PASS** | e2e asm 6/6、check 6/6、tokens 相同 |
| G10 | 强判据 P1b == P2b_full（跨实现二进制） | FAIL（预期） | 18,072,104B vs 28,080,344B（**+55.4%**）；M4 门 |
| G11 | full -O2 链 fixed point 汇总 | **PASS** | G4+G7+G8+G9+G3（全量口径） |

verdict：`M3-VERIFIED（full -O2 链（30 pass，生产入口）fixed point PASS：A1==A2、P2b==P3b、
行为等价；G3=全量 L5 双发射；G10 强判据 FAIL 属 M4 门）`。

### 4.2 full 链数值

| 项 | A1_full（P1b 发射） | A2_full（P2b_full 发射） |
|---|---|---|
| rc / pass 报告 | 0 / `passes=30 changed_funcs=15950` | 0 / 同左 |
| asm | 94,048,153B / 4,564,020 行 | 同左（逐字节相同） |
| IR | 25,779,485B / 706,314 行 | 同左 |
| 墙钟 / RSS | 113.0s / 14,885,048kB | 129.38s / 14,896,280kB |
| 链接（as+cc，固定路径） | → P2b_full 28,080,344B，as 22,951ms | → P3b_full 28,080,344B，as 21,555ms |

- G3 复发射：A1_full_re 94,048,153B、136.98s、sha 与 A1 相同。
- safe 控制链：A1_safe 94,048,664B（+511B，3 个 dict 融合槽关闭）/ IR 25,779,611B / 117.61s；
  A2_safe 131.24s；P2b_safe = P3b_safe = 28,080,360B sha `34d27c00…`。
- 行为等价：`tokens` 同 stdout；6 个 e2e 用例 asm 逐字节相同；6 个 tests/run `check` 输出相同。

### 4.3 M2@L5（G5，参考指标）与 G10

- full 链 pa -O2 IR **706,314 行 / 25,779,485B** vs stage0 `ir -O2` **532,959 行 / 19,513,538B**
  （+32.5% 行）；按同名函数配对 793 个，逐字节相同 **263（33.2%）**（函数总数 pa 2,434 / stage0 2,435）。
  首差样本与 R60 同类：`list.new{} ; list[Rec]` vs `list[unknown]`、`field.get +16` vs `+24`、
  `slots:` 定型差异——即 lower 类型推断/类布局/槽定型差异，不是 -O2 pass 顺序差异。
- G10：P1b（stage0 -O2 编 L5）18,072,104B vs P2b_full（pa -O2 自举）28,080,344B，
  +10,008,240B（+55.4%）。原因结构性：pa -O2 =「-O2 IR 管线 + canonical（-O0 契约）asm 后端」，
  C++ -O2 后端（RA/向量化/inline_opt）仍未移植（doc 135 B4）。该项按 R60 口径单列 M4 门，
  不阻塞 M3 自洽判据。

## 5. 成本（本窗口，load≈7–9，共享机；绝对墙钟只作同窗口对照）

| 阶段 | 墙钟 | 说明 |
|---|---|---|
| gen | 0.05s | 复用已有 L5（冷 gen≈19.5s） |
| build | 51.85s | P1b + P1b_safe + 独立 cache 重建 P1b_re（3×stage0 -O2 构建） |
| caps + sample | 0.83s | 10 个 CLI 探针 + 24 例 M2 抽样 |
| emit_full | 289.94s | full 链 2 次全量 L5 发射（113.0 + 129.4s）+ 2 次链接 |
| refs + parity | 6.60s | stage0 `ir -O2` L5 + IR 函数级对拍 |
| emit_safe | 298.54s | safe 控制链 2 次发射（117.6 + 131.2s）+ 2 次链接 |
| det_full | 137.75s | full 链第 3 次全量发射 |
| equiv | 0.47s | 6 e2e + 6 check + tokens |
| **合计** | **≈13.1 min** | 5 次全量 L5 -O2 发射占 629s；单次 RSS 14.6–14.9GB |

## 6. 复现

```bash
git -C /src/luo-proj/pyadamas worktree add /src/luo-proj/.wt/r61-m3-driver -b r61-m3-driver a38d6614
cd /src/luo-proj/.wt/r61-m3-driver
cmake -S . -B build/r61 -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/r61 -j8

# M3 全链（生产入口，full 链 fixed point + safe 控制链；约 13 分钟，5 次全量 L5 发射）
python3 tools/bootstrap_o2_fixedpoint.py all \
    --work /src/luo-proj/.work-m3/patched --stage0 $PWD/build/r61/pyadamas --det-full
# 结果：<work>/results/state.json 与 o2fixedpoint.json（criteria/verdict/全部数值）

# 单阶段排查：gen|build|caps|sample|emit_full|refs|parity|emit_safe|relink|det_full|equiv|summary
# 快速回归：--no-build-det（省 1 次构建）；不带 --det-full（G3 用小用例口径，省 1 次发射）

# R57 CLI 契约（应 13/13 PASS）
python3 tools/selfhost_o2_contract_check.py --pa <work>/bin/P1b

# 合并闸门（本树实测 PASS：T0 + T4-FIXPOINT，TOTAL 3:35.53，其中 fixedpoint 168.85s 冷跑）
bash tools/checkall.sh --merge
```

## 7. 负结论 / 未验证 / 风险

**负结论**

1. **M3 绿 ≠ 产物与 C++ -O2 一致**：G10（P1b==P2b_full）仍 FAIL（+55.4% 体积），asm 级 -O2 parity
   采样仍 0/24；M3 只证明「两代自举编译器以 -O2 发射同一 L5 输出逐字节相同」。
2. **M2@L5 仍低**：函数级逐字节 263/793（33.2%），canonical 语料 91.7%（22/24 抽样）不能外推到
   编译器源自身；差异主族与 R60 相同（lowering 类型推断/类布局/槽定型），属 M2 语料扩展/M4 backlog。
3. **`--emit-level=o2` 仍 fail-closed（rc=3）**：生产 -O2 入口用 `--opt-level=2`；`-O2` 短式仍 rc=2。
   若要统一 CLI 语义，需同步修改 R57 契约（`tools/selfhost_o2_contract_check.py`、doc 126），
   并对 selfhost/splice 两侧 driver 做一致改动——本轨按「不放松判据」保留现状。
4. **不涉及 selfhost/ 源码**：本轨只改生成式 driver 与 harness；如需把 `--opt-level` 接进
   `selfhost/pa_compiler.py` 的 `emit_level_gate`（例如让 `ir` 模式在自举编译器上同样接受 flag），
   会改拆分段指纹并触发五组 T4，建议另开小轨。

**未验证 / 风险**

- 跨机器、跨 `as`/`cc` 工具链未验证（链接判据依赖固定中间路径契约）。
- 本窗口 load≈7–9 且与本轮其他 R61 代理并发，墙钟只作同窗口对照；RSS 峰值单次 14.9GB。
- full 链行为等价只抽 6 e2e + 6 check（与 R60 同口径）；全量 e2e（36）+ benchmarks 未跑。
- `--opt-strict` 的 B9 误门（doc 135 B9）未在本轨修复（harness 只发 `--opt-report`）。

## 8. 交付物

- `tools/selfhost_splice.py`：L5 full driver 的 -O2 入口（`scan_emit_flags` + opt 解析接线）。
- `tools/bootstrap_o2_fixedpoint.py`：harness v2 —— 去 shim、full 链 A1/P2b/A2/P3b fixed point、
  判据 G0–G11 重排（schema `r61-m3-o2-fixedpoint/2`）。
- 本文；`docs/index.md`、`tools/README.md` 各一条入口。
- 数据（不提交）：`<work>/results/state.json`、`<work>/logs/emit-*.stderr`。
