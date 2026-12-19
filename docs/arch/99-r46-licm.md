# 99 — R46 tier C：LICM 移植到 selfhost 结构化 IR 框架（`opt_licm.py`，2026-12-11）

> 状态：**落地，opt-in 默认关、默认路径产物不变**。基线 master `34c45873`（R46 已并入
> b02ann：canonical 363/363）。worktree `/src/luo-proj/.wt/p416-licm2`，分支 `p416-licm1`。
> 交付：`selfhost/opt_licm.py`（735 行，C++ `src/opt/loop.cpp` 的 `licm_function`/`hoist_loop`
> 逐判据移植）+ `pa_compiler --opt=licm|all` + `ir_model` pass 注册（fold → licm）
> + `tools/selfhost_licm_check.py`（一键验证，含可选的 C++ LICM 差分 oracle）+ 本文件。

## 0. 结论摘要

| 项 | 结果（本机实跑；命令见 §8） |
|---|---|
| 零回归（默认路径，核心硬判据） | 不加 `--opt` 时 pa canonical 的 IR **363/363** + asm **363/363** 与 stage0 `ir/asm -O0` **逐字节相同** |
| **C++ LICM 差分 oracle**（本轮核心新判据） | `--opt=licm` 的 IR == **C++ `licm_function` 单 pass 输出 363/363 逐字节**（临时 C++ env 门控：`-O0` 降级后只跑 LICM；验证后还原、不提交） |
| 双实现对拍 | plain Python 框架参考实现 == pa 编译版 `--opt=licm` 的 IR **363/363 逐字节** |
| 结构自检 | LICM 输出 parse + `ir_func_check`：`dup_def=0 / undef_use=0 / bad_target=0`（363 例全 0） |
| 不动点 | 二次应用 == 一次 **363/363**（idempotent） |
| 语义 A/B | `--opt=licm` 产物 as+cc 链接后运行：stdout+rc 与未优化 **363/363 一致**；== CPython **363/363** |
| 管线 `--opt=all` | fold → licm 的 IR == plain Python fold→licm **363/363**；A/B 运行 **363/363 一致** |
| 形态/行数 | changed cases **73/363**、hoisted 指令 **437**、preheaders **89**、changed_funcs **77**；IR 行 55,109→55,287（+0.32%）、asm 行 377,308→379,374（+0.55%） |
| corpus 抽样 | tests/run canonical accepted **43/739**：双实现 43/43、A/B 43/43；其中 base IR == stage0 的 **38/38** 例 oracle 逐字节；CPython 35/43（未优化路径本身有既有差异，LICM 不改变该差异） |
| 文件规模 | `opt_licm.py` **735 行**（≤1200 硬限）；harness 705 行；`check_size` / `selfhost_split_check` 通过 |
| 硬闸门 | `checkall --merge --base 34c45873` **全绿（TOTAL 7:10.9）**：T0 全 PASS（suite 242/0、difftest 173/0）+ **T4 全套**（ast 734/734、check 872/872、canonical 363/363、e2e 36+25、io 10/10、**fixedpoint P1==P2 2,185,768 行 / stage2==stage3 / 行为等价 16/16**，104.0s）；stage1 分层 **6/6 ACCEPT**（L5_full 30.3s、L5 canonical 363/363 all_ok） |

## 1. 为什么（R45 §3 下一步第 3 项）

`docs/arch/98-r45-irframe.md` §3/§6 把「优化器 tier C：LICM」定为结构化 IR 框架的**首个验证 pass**：
tier A/B（fold/DCE）只验证了「IR 文本 ⇄ 对象模型 + 局部改写」，而 tier C 需要
**支配关系、自然循环、CFG 手术（新建前置块/改边）**——这三块是后续 inline/BCE/旋转/向量化
的共同地基。R45 给的估时是 3.5–6h；本轮实际（含判据移植 + 对拍排错 + harness + 文档）约
与估时同量级（见 §7）。

选 C++ `src/opt/loop.cpp` 的 LICM 做移植对象，原因：

1. 它是 C++ 侧**唯一一个「纯 CFG/数据流 + 无别名假设」**的循环 pass，移植面最干净；
2. 它的安全判据有实打实的历史 bug 账（堆槽外提段错误、float→int 异常提前、检查型下标越界），
   逐条搬过来即可对照；
3. 它的输出是**单 pass 可隔离**的（往函数块表尾部追加前置块，不改已有块内容），给「与 C++
   逐字节对拍」提供了可执行的 oracle 口径（§4.2）。

## 2. 算法与 C++ 的逐条对应（`selfhost/opt_licm.py`）

### 2.1 算法骨架（与 `licm_function`/`hoist_loop` 同）

```
licm_function(fn):
  1) CFG（succ/pred/reach）→ 支配集（迭代数据流；位集按 64 位字打包，bit 序与 C++ DomSet 相同）
  2) 自然循环：对每条回边 n->h（h 支配 n），循环体 = {h} ∪ 从 n 反向可达 h 的闭包
  3) 最多 64 轮（层叠循环：内层前置块的值被外层用到时要下一轮才可见）：
       按头块升序，对每个候选循环 hoist_loop：
         a) 循环外前驱（jump/branch 目标 == h；或布局 fallthrough b+1==h）；至少一个，否则放弃
         b) 循环内事实：被写槽（store.slot）/被写全局（store.global）/有调用（call.*/vcall）
         c) 被取地址的槽（slot.addr，全函数扫描）不搬 —— 可能被间接写
         d) vreg 定义块 / 多定义表 / hoisted_dst
         e) 反复扫描循环内块，把 hoistable 指令按发现序移出，直到不再命中
         f) 循环外前驱改跳新前置块 p；p = hoisted 指令 + jump h，追加到块表尾部
         g) 更新支配集（每轮直接重算 = C++ extend_dom_for_preheader 的等价结果）
            与循环体（p ∈ loop i ⇔ i != h 且 h ∈ loop i）
```

### 2.2 hoistable 判据（C++ `hoistable` switch 逐 case；安全面一条不少）

| 指令 | pa 判据 | 语义理由（C++ 注释/历史 bug） |
|---|---|---|
| `const.int/float/str/none/big`、`func.addr` | 直接可搬（先过 may_raise + 有 dst） | 常量/函数地址无副作用；`const.str` 的常量字符串不可变 |
| `cmp.*` | 两操作数 operand_ok **且**都为 numeric（bool/int/float） | 非数值比较可能走 unknown 路径 |
| `un.neg/pos/bitnot/not` | 源 vreg numeric + operand_ok | 源类型拿不到就不搬（保守） |
| `bin.*` | 结果类型 numeric + 安全算符（float: add/sub/mul；int: add/sub/mul/and/or/xor）+ 两操作数 operand_ok 且 numeric | div/floordiv/mod 可能抛（除零），pow 可能抛/慢 |
| `convert` | 目标 numeric + 源 numeric + operand_ok | **float→int 可能抛**（cvttsd2si 哨兵），已由 may_raise 拦掉；其它数值转换可搬 |
| `load.slot` | 非堆槽 + 循环内未 store + 全函数未取址 | 堆槽外提 = 0.419 nbody 段错误（帧记录按栈地址读值 + 循环内 IndexStore/RC 间接改写）；取址槽可能被间接写 |
| `load.global` | 循环内无调用 + 该全局未被写 | 调用可能改全局；全局写入直接改 |
| 其它（`index.get`/`index.set`/`call.*`/`field.get`/`len`/…） | 一律不搬 | 检查型下标抛越界、外提会让零次循环也抛（0.676 的 float→int 教训同族） |

**operand_ok**（C++ 同）：`hoisted_dst` 放行；多定义 vreg 拒绝；无定义（形参等）放行；
定义在循环内拒绝；否则要求「头块 h 支配定义块」。

**前置块语义**：p 只在真正进入循环时执行一次 —— 零次循环不会执行被外提指令，
所以即使「可能抛异常」判据漏了也不会改变异常时序（看得见的第二道防线）。

### 2.3 语言层差异（其余逐条相同）

- pa 无 `unordered_set/map`、无引用：用定长 `list[int]` 做位集/标记表，按下标回写；
- 支配集用 `list[int]`（每字 64 位）逐位与 C++ `DomSet` 同 bit 序：`dom[b>>6]` 的第 `b&63` 位；
- C++ 用 `extend_dom_for_preheader` 增量维护支配集；pa 每次 hoist 后**直接重算**
  （C++ 该函数的注释声明「结果与重新 compute_dom 逐位相同」；逐字节 oracle 已证等价）；
- C++ `fn.vreg_ty` → pa 从 canonical IR 的 `; typ` 注解重建（语料 20,440 条 def **无一条缺注解**，
  `tools/selfhost_licm_check.py` 的 dump 统计口径）；
- `numeric_ty = Bool|Int|Float`（**不含定宽整数**；u64 不是 numeric_ty）按 C++ `common/type.h` 表；
- 堆判定 = **非堆白名单** `int/bool/float/None/unknown/i8/i16/i32/u8/u16/u32/u64/ptr/method`，
  其余一律按堆（含 list/dict/tuple/str/bytes/big/类/函数/Optional/未知识别名）。错判方向必须是
  「少搬」：新增非堆 kind 时忘了登记只会少搬（不会算错），而把堆槽当非堆会重演 0.419 段错误；
- 文件内变量名不跨类型复用（pa 类型检查器单函数内变量名绑定一次类型；实现时踩到、已规避）。

## 3. 框架/链路改动

| 文件 | 改动 |
|---|---|
| `selfhost/opt_licm.py`（新） | LICM 本体（735 行，≤1200 硬限）；`LICM_STATS=[hoisted, preheaders, loops, changed_funcs]`；`opt_licm_text` / `opt_licm_report` |
| `selfhost/ir_model.py` | `IR_PASS_ORDER = ["fold", "licm"]` + `ir_run_pass` dispatch；**修 `ir_block_succs`**：`return` 收尾的块不再按布局补 fallthrough（C++ `loopcfg::build_cfg` 对 `return` 这种 terminator 不补边；语料 1,046 个 `return`，其中 29 个不是函数尾块——原实现会凭空多出入口边，自然循环/前驱判定因此错误） |
| `selfhost/opt_fold.py` | 门控入口扩展：`opt_apply` 支持 `licm`（单 pass）与 `all`（fold→licm，一次 parse）；`opt_report` 分口径打印 |
| `selfhost/pa_compiler.py` | `--opt=licm` / `--opt=all`（默认 `--opt=none` 路径零调用、逐字节不变） |
| `tools/selfhost_manifest.py` | `opt` 组 = `opt_fold.py` → `opt_licm.py`（组内顺序 = C++ 固定 pass 顺序 fold → licm） |
| `tools/bootstrap_fixedpoint2.sh` | L5 源码指纹文件表补 `opt_licm`（漏了会命中旧 L5 缓存，R44 同类遗留） |
| `tools/selfhost_split_check.py` | `pa_compiler` 组的「拆后合法改动」白名单 sha 同步（R44 --opt=fold → R46 --opt=licm/all） |
| `tools/selfhost_licm_check.py`（新） | 一键验证：零回归 / 双实现 / C++ 差分 oracle（可选，自动临时 worktree）/ A-B 运行 / 不动点 / 管线 / corpus |
| `selfhost/README.md`、`docs/index.md` | 组/文件表与轮次索引更新（本文件登记） |

## 4. 验证口径（全部本机实跑，2026-12-11）

### 4.1 一键验证（`tools/selfhost_licm_check.py`）

```bash
# 全口径（含临时 C++ oracle 构建）：~67s
python3 tools/selfhost_licm_check.py --build-oracle
# 不含 C++ oracle：~62s；快速（只 IR 口径）：~15s
python3 tools/selfhost_licm_check.py
python3 tools/selfhost_licm_check.py --no-corpus --no-run
```

| # | 口径 | 结果 |
|---|---|---|
| [1] | stage0 `ir/asm -O0` 生成全部 canonical 用例基线（固定 canonical 对拍同组 13 个简化开关） | 363/363 + 363/363 |
| [2] | pa 不加 `--opt`：canonical `.ir` + asm 与 stage0 `ir/asm -O0` 逐字节 | **363/363 + 363/363** |
| [3] | pa `--opt=licm` 的 `.ir` == plain Python 框架参考实现（双实现，逐字节） | **363/363** |
| [4] | pa `--opt=licm` 的 `.ir` == C++ `licm_function` 单 pass 输出（差分 oracle，逐字节） | **363/363** |
| [5] | as+cc 链接 base / licm 两份产物，A/B 运行 stdout+rc；并对 CPython 计数 | **363/363 一致；CPython 363/363** |
| [6] | 不动点：对 LICM 输出二次应用 == 一次 | **363/363** |
| [7] | 结构自检：LICM 输出 `ir_func_check`（dup_def/undef_use/bad_target） | 全 0 |
| [8] | `--opt=all`（fold→licm）：IR == plain Python fold→licm、A/B 运行 | **363/363 + 363/363** |
| [9] | tests/run canonical accepted 子集（43/739）：双实现 / A-B / oracle（base IR==stage0 的 38 例） | 43/43、43/43、38/38 |

### 4.2 C++ LICM 差分 oracle 的口径（本轮的强判据）

**问题**：C++ 的 LICM 跑在 `-O2` 全管线里（fold→inline→…→licm→…），且 `-O2` 的降级形态与
`-O0` 不同，无法直接拿 `-O2` 产物当单 pass oracle。

**做法**（临时验证仪表，**不提交、不回写主树**）：在**临时 git worktree** 里给 C++ 加两个 env 门控：

1. `src/opt/opt.cpp`：`optimize_ir()` 开头若 `PYADAMAS_LICM_ORACLE=1`，只对每个函数跑
   `licm_function(*f, m.globals.size())` 后 `return`（其余 pass 全跳过）；
2. `src/lower/lower.cpp`：`PYADAMAS_LICM_ORACLE=1` 时 `-O0` 也进入 optimize 块（强制 opt 入口）。

于是 `pyadamas ir -O0 <case>` 输出的就是「**`-O0` 降级（与 pa canonical 输入逐字节相同）
+ 只跑 C++ LICM**」的 IR。pa 侧对同一份 `-O0` IR 跑 `--opt=licm`，两边逐字节比较。

- 该门控由 `tools/selfhost_licm_check.py --build-oracle` **自动完成**：`git worktree add --detach`
  （HEAD）+ 锚点字符串替换（锚点缺失/不唯一会 fail-closed 报错并 FAIL）+ `cmake -S/-B` +
  `--target pyadamas` + 生成/比对，结束后 `git worktree remove`（C++ 改动只在临时目录，
  不会出现在仓库 diff 里）；
- 复现：命令见 §8；本轮实跑 HEAD=`6fa6ea5e`（含 R46 b02ann 合并）；
- 口径边界：**只覆盖「-O0 降级 IR + LICM 单 pass」**；C++ `-O2` 里 LICM 之后的 pass
  （forward_slot/BCE/旋转/向量化…）不在本轮范围，也**不改变 C++ 产物**（本 pass 只在 pa 编译器的
  `--opt=licm` opt-in 路径生效）。

### 4.3 硬闸门（checkall）

命令：`bash tools/checkall.sh --merge --base 34c45873`（改动面 11 文件；`--plan` 命中 **T0 +
T4-AST/CHECK/CANON/E2E/IO/FIXPOINT**，T1/T2/T3 正确跳过——无 src/、runtime/、net 改动）。
**全绿，TOTAL 7:10.88（jobs=16）**：

| 闸门 | 结果 | 备注 |
|---|---|---|
| T0 build / suite / difftest | PASS | suite 242 ran ok / 0 失败；difftest 173 例 0 不一致 |
| T0 check_size / binary_size / win64 / mn | PASS | avx512 SKIP（perf 不可用，非回归） |
| T4-AST | PASS **734/734** | 74.7s |
| T4-CHECK | PASS **872/872**（100%，阈值 85%） | 80.0s |
| T4-CANON | PASS **pass=363 fail=0、ir_ok=363**，runtime 抽样 290 例全 ok | 66.4s、asm 总行 377,308 |
| T4-E2E | PASS **36/36 + neg 25/25** | 18.3s |
| T4-IO | PASS **10/10**（canonical/auto/e2e/neg/stage0 全过） | 13.8s |
| **T4-FIXPOINT** | PASS **P1==P2（2,185,768 行逐字节）、stage2==stage3、行为等价 16/16** | 104.0s |

stage1 分层验收（`python3 tools/selfhost_splice.py stage1`）：**6/6 ACCEPT**
（L0_lexer/L1_parser/L2_frontend/L3_full/L4_typecheck/L5_full；L5_full 30.3s、编译版 pa_compiler
22,559 行、L5 canonical ref/accepted/ir/asm **363/363**、all_ok=True；用时 152.2s）。

## 5. 集成点与门控

- **默认关**：不加 `--opt` 时 `ir_model`/`opt_licm` 零调用，lower 文本直接落盘，IR/asm 逐字节不变
  （[2] 363/363）；`--opt=licm` / `--opt=all` 为显式 opt-in。
- **pass 顺序**：`IR_PASS_ORDER = [fold, licm]`；`pa_compiler --opt=all` = fold → licm，
  与 C++ 固定 pass 顺序的 `fold … licm` 相对次序一致（C++ 中间还有 inline 等未移植 pass）。
- **自举链路**：新文件进 manifest `opt` 组 → `--emit compiler` 自动展开；L5 指纹/拼接顺序无需
  其它手工同步（bfp2 已补；`tools/selfhost_splice.py` 走 group 列表自动含新文件）。
- **统计**：`---opt=licm` 时 stderr 打 `opt=licm hoisted=… preheaders=… loops=… changed_funcs=…`；
  `--opt=all` 另打 fold 一行。

## 6. 怎么读收益 / 边界与风险

1. **行数不是收益**：IR 行 +0.32%、asm 行 +0.55% —— 每次外提新增一个前置块 + 一条 jump，
   而外提指令本身只是从循环体搬到前置块（行数不省）。LICM 的收益是**循环体内每轮少执行**，
   要看运行时（Ir/墙钟）。C++ 侧该 pass 的性能收益在历史轮次已记录（nqueens/nbody 等）；
   本轮 pa 侧移植**不改变 C++ 产物**，所以 12 基准性能数字不受影响（无需复测基准）。
2. **保守面（都是 C++ 既有口径，不是 pa 新增）**：无别名分析 → 循环内有任何 call 就不搬
   `load.global`；堆槽一律不搬；取址槽不搬；可能抛异常的指令不搬；检查型下标不搬。
   收益形态因此在 nbody/nqueens 类「纯标量算术不变量」上最明显。
3. **堆判定白名单**：见 §2.3。方向安全（少搬），但新增非堆 kind 不登记会少搬；
   `tools/selfhost_licm_check.py` 的 [3][4] 逐字节口径会在出现新 slot 类型时暴露差异（对拍不过），
   不会静默。
4. **has_handlers / generator**：含 `eh.begin/end/landing.pad` 的函数整函数跳过（C++ 同）；
   generator 的 `gen.*` op 不在 canonical `IR_ALL_OPS`，parse 已 fail-closed。
5. **轮数上限 64**（与 C++ 同）：层叠循环需要下一轮；有变化一定继续，不会漏提。
6. **未覆盖**：native 后端路径（LICM 只接 canonical 路径的 `--opt`）；C++ `-O2` 全管线里
   LICM 前后 pass 的交互（未移植 inline/BCE/旋转）；性能基准（pa 编译器的产物不是性能路径）。
7. **临时 oracle 门控不提交**：C++ 源码若变化，harness 会打印「锚点缺失/不唯一」并 FAIL
   （fail-closed，不会静默按旧口径给 PASS）。

## 7. 工时与「框架首个 tier C pass」的复盘

R45 §6 的估时是 **3.5–6h**（agent 工时口径）。本轮实测 **agent 墙钟 ≈ 35 min**
（19:42:09 → 20:17:15，含临时 C++ oracle 构建、两轮全量验证、checkall 7:10.9、
stage1 6/6 的 152.2s、文档；口径 = 子代理会话墙钟，非人类工时）。

| 工作块 | R45 估时 | 本轮实际（墙钟，含验证） |
|---|---|---|
| 支配树（迭代数据流 + 位集） | 0.5–1h | ~8 min（`ir_func_succs` 的 return-fallthrough 坑在写 CFG 时发现并修） |
| 自然循环 + preheader 插入 | 1–1.5h | ~12 min（反向可达闭包 + branch 双目标改边 + 尾部追加块） |
| 不变量/安全判据 | 1–1.5h | ~10 min（逐 case 对 C++；堆白名单/取址槽/多定义/may_raise） |
| hoist + 验证管道 | 0.5–1h | ~10 min（harness + C++ oracle 自动化；骨架一次通过） |
| 两轮全量验证 + 闸门 + 文档 | — | ~10 min（含 checkall 7:10.9、stage1 152.2s、固定点 104s 是机时，非人力） |
| **合计** | **3.5–6h** | **~35 min** |

**判负/复盘**：远低于估时下端的直接原因 —— ① C++ 判据就在仓库里、可逐条对照；② R45 已把
parse→emit 字节保真、CFG/use-def、pass 注册、harness 模式铺好；③ 主要时间花在**验证管道**
（C++ 差分 oracle 的隔离门控 + 自动化）而不是算法本身。给后续 tier C/D 的修正：估时里应把
「单 pass 隔离 oracle」按 1–2h 单列（一旦 C++ pass 不能单 pass 隔离，就没有字节级判据，只剩
语义等价，验证强度会掉一档）。

**框架能力评估更新**：

- 框架已有 CFG/use-def/块号重编号/parse→emit 字节保真，tier C 真正缺的只有「支配+循环」
  两块分析（本轮各 ~40min–1h 写在 pass 内，暂未抽公共 helper）；
- CFG 手术（新建块/改边/尾部追加）只需要 list 操作 + `ir_inst_set`，**不需要新 helper**
  （R45 建议的 2–3 个 helper 可延后到第二个循环 pass 再抽，避免过早抽象）；
- 可复用的验证资产：C++ 差分 oracle 模式（临时 worktree + env 门控 + 锚点替换）可平移到
  后续 pass（inline/BCE/旋转）——只要 C++ pass 能「单 pass 隔离」且输入形态可比。

## 8. 复现命令

```bash
# 一键全口径（含 C++ LICM 差分 oracle；~67s）
python3 tools/selfhost_licm_check.py --build-oracle
# 不含 oracle（~62s）；快速（只 IR 口径，~15s）
python3 tools/selfhost_licm_check.py
python3 tools/selfhost_licm_check.py --no-corpus --no-run
# 单例看 LICM 形态/收益（stderr 的 opt=licm 统计行）
python3 tools/selfhost_manifest.py --emit compiler > /tmp/pa_src.py
build/lead/pyadamas build -O1 -o /tmp/pa_compiler /tmp/pa_src.py
/tmp/pa_compiler tests/selfhost/asm_cases/big_loop.py /tmp/x.s --mode=canonical --opt=licm
# 闸门（本分支改动面：selfhost → T0 + T4-CANON/E2E/IO + T4-FIXPOINT）
bash tools/checkall.sh --merge --plan
bash tools/checkall.sh --merge
```

### 附：临时 C++ oracle 门控的等价改写（人工复现用；harness 已自动做）

```diff
--- a/src/opt/opt.cpp
+++ b/src/opt/opt.cpp
@@ include 后加
+#include <cstdlib>
@@ optimize_ir() 开头（if (opt_level < 2) return; 之后）
+    const char* licm_oracle = std::getenv("PYADAMAS_LICM_ORACLE");
+    if (licm_oracle != nullptr && licm_oracle[0] != '0') {
+        for (auto& fptr : m.funcs) licm_function(*fptr, m.globals.size());
+        return;
+    }
--- a/src/lower/lower.cpp
+++ b/src/lower/lower.cpp
@@ lower_module() 的 optimize 条件
-    if (res.errors.empty() && options.opt_level >= 2) {
+    const char* licm_oracle_env = std::getenv("PYADAMAS_LICM_ORACLE");
+    const bool force_opt = licm_oracle_env != nullptr && licm_oracle_env[0] != '0';
+    if (res.errors.empty() && (options.opt_level >= 2 || force_opt)) {
@@ optimize_ir 调用
-        optimize_ir(res.mod, options.opt_level, options.loop_opt, options.inline_opt);
+        optimize_ir(res.mod, options.opt_level >= 2 ? options.opt_level : 2,
+                    options.loop_opt, options.inline_opt);
```

构建后 `PYADAMAS_LICM_ORACLE=1 <stage0> ir -O0 <case.py>` 即得 C++ 单 pass LICM 的 IR。

