# R50 inline：静态小函数内联移植（opt_inline.py，tier C/D）

结论：inline（C++ `src/opt/inline.cpp`）作为 pa 侧第 5 个 opt-in pass 落地 ——
`selfhost/opt_inline.py`（1185 行）+ `--opt=inline`（独立链）/ `--opt=all`
（fold → inline → licm → ilv → bce，与 C++ 固定 pass 相对顺序一致），默认路径零调用、
产物逐字节不变。canonical 404 默认路径 IR+asm 404/404 零回归；与 C++ 受控链 oracle
（-O0 上仅跑 inline#1 → rewrite_direct_calls → inline#2，且 vreg 编号截到文本口径）
**404/404 逐字节**。

## 1. 可行性诊断（为什么能逐字节）

C++ inline 的内核是三个函数：`inline_calls_in_function`（含 `analyze_callee` /
`inline_at` / `release_inlined_slots_at_returns`）、`rewrite_direct_calls`，外加模块级
`collect_static_func_globals` / `recursive_functions`。pa 侧是 IR 文本 -> IR 文本，
绝大多数判据都能从 canonical IR 文本直接读出：

| 判据 | 文本可观测性 |
|---|---|
| 调用点解析（call.direct idx / func.addr / 静态函数值 global） | 可（`call.direct fN`、`func.addr fN`、`load.global gN` + store 唯一性） |
| 递归保护 | 可（调用图边全在文本里） |
| size/块数/实参个数 | 可 |
| 形参只读替换（subst） | 可（槽是否被 store.slot/slot.addr 写） |
| need_zero（must-赋值数据流） | 可（CFG + store.slot 全在文本里） |
| has_handlers | 可（eh.begin/eh.end/eh.landing.pad） |
| slot_owned / slot_unknown | **不可见** → 由降级器发射的 IR 形状机械反推（见 §2） |
| can_inline（闭包/装饰器/varargs） | **不可见** → 可解析 IR 上由「无 eh.* + 非 `__pa_new_*`」判据覆盖（见 §2） |
| vreg_nonneg（R15 非负标记） | **不可见** → 只影响 asm 侧常数取模选路，不改 IR 字节 |

关键观测（`PYADAMAS_INLINE_DIAG` 临时补丁，不提交 C++）：canonical 404 语料里
**零闭包/零装饰器/零 varargs/零生成器**；候选 callee 里 `can_inline=0` 的只有
`has_handlers` 与 `__pa_new_*` 合成类构造包装两类，其余全为 1。所以「can_inline 文本
判据」在 canonical 上与 C++ 完全等价。

## 2. 文本层口径（与 C++ 内部状态的差异，显式登记）

1. **slot_owned**：= 「该槽存在 load.slot 且其 dst 被 `pa_rc_dec`/`pa_rc_dec_unknown` /
   `pa_rc_dec_exit` 消费」（lower 的 exit release/覆盖释放同形）。oracle 内部 flag
   逐槽对拍 790/790 一致（含 11 个 borrow 槽、6 个 param-reassign 槽）。
2. **slot_unknown**：= 槽静态类型为 `unknown`。oracle 逐槽 790/790 一致。
3. **can_inline**：可解析 IR 上 = 无 eh.* op 且非 `__pa_new_*`。canonical 语料零
   闭包/装饰器/varargs/生成器；这些形态本身会让 IR 模型 fail-closed（`func.code`/`gen.*`
   不在 canonical 全集），所以不存在「能解析但 can_inline 判错」的输入。
4. **vreg 编号**：C++ `vreg_ty` 含 lower 期已删指令的尾部幽灵；pa 用「文本最大 vreg+1」
   并显式维护每函数 nv（内联追加也计入）。oracle 用 't' 模式把 vreg_ty 截到同一口径，
   否则 nqueens 等用例会差 2 个幽灵 vreg（R49 ILV 已记录同现象）。
5. **vreg_nonneg**：内联克隆体在 pa 侧无该标记，asm 侧常数取模可能走有符号魔数路径
   （每轮多几条）；IR 逐字节对拍不受影响。**已知 asm 侧性能差，不是错误。**

## 3. 实现范围（逐条对应 C++）

`opt_pass_inline` = `inline#1` → `rewrite_direct_calls` → `inline#2`（固定 pass 顺序；
C++ 在 inline#2 之后的 `self_unroll` 是独立 pass，本轮不移植）。

- analyze_callee：槽替换表、must-清零数据流（与后端 `slots_needing_zero` 同口径）、
  uses/n_returns。
- inline_at：非替换槽按序追加（类型 + ownership 拷贝）→ ret_slot → vmap/vreg 基数 →
  zero → entry 指令（need_zero 的「先释放再清零」/形参接线）→ 单块就地克隆或
  多块 CFG 手术（克隆块紧挨调用块 + `inline.cont`，旧块目标 +nb+1）→ 直返融合
  （Mov/ConstNone/fuse 上一条纯指令）→ `release_inlined_slots_at_returns`（插在
  VtShutdown/GcShutdown/RcShutdown 之前，不是 Return 之前）。
- rewrite_direct_calls：静态可解析调用点 `call %f(...)` → `call.direct fN(...)`。

判定门限保持 C++ 原判据（48 指令 / 12 块 / 24 点 / 256 增长）；C++ 里 INLINE_OPT
放宽实验的负面结论不重复。

## 4. 验收数据

数据由 `python3 tools/selfhost_inline_check.py --build-oracle` 复现（口径见 §5）。

| 项 | 口径 | 结果 |
|---|---|---|
| canonical 404 默认路径零回归 | pa canonical（无 --opt）的 IR+asm vs stage0 `ir/asm -O0` | **404/404 IR、404/404 asm 逐字节** |
| 双实现对拍 | plain Python `opt_inline_text(stage0 IR)` vs pa `--opt=inline` 的 .ir | **404/404 逐字节** |
| C++ 受控链 oracle | -O0 + [inline#1→rewrite_direct_calls→inline#2]（'t' 文本口径 vreg）vs pa `--opt=inline` .ir | **404/404 逐字节** |
| inline 路径 asm（超集证据） | oracle `asm -O0`（同链）vs pa `--opt=inline` 的 .s | 399/404 逐字节；5 个 float 例仅栈帧大小不同（C++ 内部 owned/scan mask 文本不可见），5/5 运行 stdout+rc == 基线 == CPython |
| 命中面 canonical | [base→inline] 增量 | 236/404 例、649 个内联点；指令 +9066、静态调用 -587 |
| 命中面 bench 12 | 同上 | 4/12（binary_trees / collatz / matmul / spectral_norm）、6 点；指令 +164、静态调用 -6 |
| 命中面 tests/run 739 | 同上 | 245/739 例、1701 点；指令 +32494、静态调用 -1600；196 例 IR 模型既有缺口 fail-closed（cimport/struct/with/闭包等） |
| bench oracle 对拍 | 可进 canonical 的 bench 例 | 7/12 可编译（另 5 例是 pa lower 既有缺口，未加 --opt 同样失败）；**7/7 逐字节**（含 collatz、spectral_norm） |
| 基准 A/B（oracle -O0 base vs -O0+inline，ABBA 7 轮，pin；两次独立运行） | min/med 墙钟 | 最终跑：binary_trees −1.1%/+0.3%；collatz −0.8%/+0.2%；matmul +0.7%/+5.9%；spectral_norm −0.4%/+1.1%（另一次 ±30% 级抖动）—— bench 命中仅 6 个内联点，**-O0 受控链不给出可信收益结论**；与 C++ `inline.cpp` 的 INLINE_OPT P1 负结论同向 |
| nqueens / fib | inline 候选 | 0：fib 递归被 recursive 保护整类跳过；nqueens 唯一候选 count（83 指令）超 48 指令门限 |
| 自举冒烟 | pa `--opt=inline` 产物 as+cc 运行 | inline.cont 出现、stdout+rc == 未优化 == CPython |
| check_size | `bash tests/check_size.sh` | 通过（opt_inline.py 1185 ≤ 1200） |
| 自举闸门 | stage1 分层 / stage2 fixed-point | 见 §4.1（本轮实跑全绿） |

## 5. 风险与未验证

- 非 canonical 输入（闭包/装饰器/varargs/生成器）由 IR 模型 fail-closed（`--opt` 报
  ValueError 而不是静默错改）。`__pa_new_*` 之外的合成函数若在其它语料出现，文本层
  无法识别其 can_inline=false（canonical 404/bench 12 已覆盖；tests/run 的装饰器/生成器
  语料多数本身不可解析）。
- slot ownership 反推依赖 lower 的释放形状；若 future lower 改变形状，本 pass 需同步
  （check 工具的 oracle 对拍会立刻暴露）。
- 未移植 self_unroll（INLINE_OPT P3 纯标量自递归单层展开）；nqueens/fib 的 inline
  候选面为 0（fib 递归被保护、nqueens 函数超 48 指令块数/指令数门限），与 C++ 默认 O2
  的差异只在 self_unroll。
- 本 pass 的 A/B 收益在 -O0 受控链上噪声大（见数据），不能据此推断 O2 全流水线收益；
  C++ 侧 INLINE_OPT P1 的放宽实验也无语料收益（inline.cpp 注释），本轮只做忠实移植。

### 4.1 闸门（本分支实跑）

| 闸门 | 结果 |
|---|---|
| check_size（`bash tests/check_size.sh`） | 通过（opt_inline.py 1185 ≤ 1200；其余文件未新增超限） |
| stage1 分层（`bash tools/selfhost_stage1_frontend.sh --require-stage1`） | **6/6 ACCEPT，stage1-full 达成**（L5_full 接受；L5 canonical 基线 ref_ok=404/404 accepted=404 ir=404 asm=404；全口径 all_ok=True） |
| stage2 fixed-point（`bash tools/checkall.sh --fixedpoint`，PYADAMAS_BIN=主仓 build/lead） | **PASS**：P1==P2（2,641,619 行逐字节）、stage2==stage3、行为等价 16/16；133.13s |
| canonical 404 默认路径 | IR+asm 404/404 逐字节（rebase 后复跑：零回归/双实现/oracle 各 404/404） |
| split_check（`python3 tools/selfhost_split_check.py`） | OK（rebase 到 `e3444026` 后 6 组逐字节；pa_compiler 组后置改动指纹按实跑重算 = `cee1a806cc649b75`） |
| manifest | `tools/selfhost_manifest.py` opt 组 = fold -> licm -> bce -> ilv -> inline（唯一拼接来源；L5 splice 已含 opt_inline.py） |

