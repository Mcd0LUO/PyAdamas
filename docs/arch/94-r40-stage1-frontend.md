# 94 — R40 stage1-frontend 收尾：L4_typecheck 被 pa 编译器接受（accepted 5/5；check 739/739；check_diff 872/872；canonical 318/318）

> 日期：2026-12-11 ｜ 基线：master `06206c44`（R39 已合并：stage1-frontend 4/5、canonical 316/316）｜分支：`p410-l4split`
> 唯一构建者：stage0 = 主仓库 `build/lead/pyadamas`（0.952）。本代理**未构建 C++ 编译器、未改 src/runtime/opt**；
> 改动面 = `selfhost/lower_expr.py`、`selfhost/asm_emit.py`、`selfhost/typecheck.py`（+2 行 latent bug 修复）、2 个 canonical 用例、本文档 + `docs/index.md`。

## 0. 结论（先看这个）

| 口径 | 结果 | 证据 |
|---|---|---|
| stage1-frontend（`bash tools/selfhost_stage1_frontend.sh --stage0 build/lead/pyadamas`） | **达成** | accepted **5/5**；`stage1-frontend(L4_typecheck): 达成`；L4 首错 `-`；G 缺口 0 项；全跑 64.0s |
| L4_typecheck canonical | **ACCEPT** | 9162 行拼合件，4,747 ms 发射 15.5 MB .s；随后 cc 链接、全语料对拍 |
| L4 钩子里程碑 | **达成** | tokens：vs_baseline 739/739 + vs_stage0 739/739；check：vs_baseline 739/739 + vs_stage0 739/739 |
| check_diff 扩展语料（tests/run+tests/fail+tests/strict） | **872/872（100.0%）** | agree=872；pos 738/739（1 例 tests/run 本身 stage0 check 非 0）、neg 117/117、line 117/117、fp=0、fn=0 |
| canonical 全链 | **318/318 逐字节 + run-ok** | pass=318 fail=0；ir_ok=318；runtime_ok=318；340,411 行 asm；= 既有 316 + split/异常 str 各 1 例 |
| 回归 | 全绿 | e2e 36/36 + 负例 25/25；io e2e native/auto/canonical 各 10/10 + 负例 3/3；ast 734/734；standalone check_diff 见 §3 |
| L0/L1/L2/L3 | 未回归 | 同一次 harness 仍全部 ACCEPT（5/5），各自钩子里程碑保持 |

一句话：**stage1-frontend 完整**——L0..L4 五层全部被 pa 编译器（stage0 编译出的自举编译器）接受，且被接受层的产物在
tokens/ast/check 三个语义口径上与 stage0 全语料逐字节一致；下一堵墙是 **L5 = 整个 21k 行编译器**（拼接 lower/asm 段）→ stage2 fixed-point。

## 1. L4 的缺口不是「只有 str.split」：三处，按首错依次暴露

R39 记录的 L4 首错 `method call .split` 是**第一处**；修完后又依次暴露两处。R39 的 21 项构造清单/最小 repro 是
「构造级」口径，覆盖不到这三种更细的形态（方法调用特化 / 未声明目标的 AugAssign / 异常值转 str）：

| # | 形态 | 出现处 | R39 阶段可见性 | 本轮处理 |
|---|---|---|---|---|
| 1 | `str.split(...)` 方法调用 | `typecheck.py` 7 处 | 首错（可见） | §1.1 lower 建模 |
| 2 | `di += 1` / `ki += 1` 未声明局部（AugAssign 目标未知） | `typecheck.py` `Checker.parse_sig`（2299–2342） | 被首错挡住（不可见） | §1.3 修 typecheck.py latent bug（+2 行） |
| 3 | `str(异常值)`（Exception→str 转换） | `typecheck.py` `run_main`（5155/5163 等） | 被首错挡住（不可见） | §1.2 lower + asm 白名单 |

三处按顺序修完后 L4 ACCEPT；期间**没有**再出现第 4 处缺口（canonical 发射 15.5 MB .s 成功），与 R39「其余 20 个构造全部 accepted」一致。

### 1.1 `str.split` → `pa_str_method`（StrOp SplitWs=8 / SplitSep=9 / SplitWsMax=40）

stage0 `ir -O0` 探针（简化开关同 `tools/selfhost_asm_diff.sh`，含 `PYADAMAS_EXIT_DEC_ELIDE=0`）实测 IR 口径：

```
# split()          → SplitWs=8：const.int 8 → 0/0/0；call.rt pa_str_method(recv, 8, 0, 0, 0)    ; list[str]
# split(sep)       → SplitSep=9：sep → const.int -1 → const.int 9 → 0；
#                    call.rt pa_str_method(recv, 9, sep, -1, 0)  ; list[str]
# split(sep, n)    → 同上但 maxsplit=n（sep → n → 9 → 0 的常量创建顺序）
# split(None[, n]) → SplitWsMax=40：maxsplit（默认 -1）放 a0；call.rt pa_str_method(recv, 40, maxsplit, 0, 0)
# 三种形态之后都紧跟 call.rt pa_rc_temp(%v)（list[str] 是 RC 堆对象）
```

- `selfhost/lower_expr.py`：`method_ret_ty` 把 `split` 的类型面补成 `list[str]`（for 迭代元素 = str、注解赋值、len/下标全走既有容器通路）；
  `gen_method_call` 增 `split` 分支，**按 stage0 的常量创建顺序**（recv → sep → maxsplit → op → a2）发射，
  `emit_str_method` 的 `is_heap(list[str])` 自动补 `pa_rc_temp`（借用口径：写槽走 `pa_rc_inc`，不是 `pa_rc_temp_take`）。
- `selfhost/asm_emit.py`：**无需改动**——`pa_str_method` 已在 `GENERIC_RTS` 白名单（返回指针在 %rax），list[str] 与 str 同 ABI。
- RC 口径：结果 list 由临时栈兜底，与 stage0 `emit_op` 的 `push_temp(v)` 一致；空串接收者/空结果 list 走同一路径（运行时返回空表）。

### 1.2 `str(异常值)` → `pa_exc_value_str`

stage0 `convert_to Exception→Str` 的 -O0 形态：

```
%17 = call.rt pa_exc_value_str(%16)  ; str
_ = call.rt pa_rc_temp(%17)          ; （push_temp；写槽时是 rc_inc，不是 take）
```

- `selfhost/lower_expr.py`：`gen_call` 的 `str` 分支新增 `IR_EXC`（`Exception`）来源；`call.rt pa_exc_value_str` + `rc_temp_push_borrowed`（与 stage0 push_temp 同口径，无 fresh）。
- `selfhost/asm_emit.py`：`GENERIC_RTS` 补 `pa_exc_value_str`（普通 ABI：实参 %rdi，返回 str* 在 %rax）。
- 这也是 L4 run_main 里 `str(e2)/str(e3)/str(e)` 的必需能力；异常值本身仍按 R38 G15 的零开销异常通路。

### 1.3 typecheck.py latent bug：`Checker.parse_sig` 的 `di`/`ki` 从未声明

`Checker.parse_sig`（`selfhost/typecheck.py:2274`）在 posd/kwd 参数分支里使用 `di += 1` / `ki += 1`（2299–2342），
但函数体内**没有** `di: int = 0 / ki: int = 0` —— 对照 `c_parse_sig`（1616）可见是复制时漏了初始化（latent bug）。
CPython 语义下走到该分支会 NameError；stage0 把「未声明目标的 AugAssign」绑定成 unknown 槽（`slots: s1=unknown` +
`bin.add` unknown + `rc_inc_unknown/rc_dec_unknown`）所以基线 L4 能 build、check 对拍也没暴露（语料未走到该分支）。

修法：在 `parse_sig` 的 `kinds` 之后补两行 `di: int = 0` / `ki: int = 0`（与 `c_parse_sig` 同形）。这是本轮**唯一**
`typecheck.py` 改动；7 处 `split` 使用点（1456/1500/1621/2169/2279/3024/4874）未动。修后 check_diff 仍 872/872、
L4 钩子 check 739/739 不变（分支未达，行为不变）。

## 2. 验证（全部实跑，本机 Linux x86-64；stage0 = 主仓库 build/lead/pyadamas）

### 2.1 stage1 分层验收（`bash tools/selfhost_stage1_frontend.sh --stage0 build/lead/pyadamas`；全语料；64.0s）

```
L0_lexer      1001 行  L1_parser 2967 行  L2_frontend 4761 行  L3_full 5756 行  L4_typecheck 9162 行
build L0..L4            rc=0（226/714/1251/1420/2600 ms）
canonical L0..L4        ACCEPT 5/5（252/1097/2209/2573/4747 ms）
stage0 基线 L0 tokens 739/739、L2 ast 734/734、L3 tokens+ast 739/739+734/734、L4 tokens 739/739+check 739/739
3b 扩展语料 check_diff  checked=872 agree=872 (100.0%)  pos=738/739 neg=117/117 line=117/117 fp=0 fn=0
钩子（pa_compiler 产物 → cc → 全语料对拍）：
  L4 tokens vs_baseline 739/0 + vs_stage0 739/0 达成；check vs_baseline 739/0 + vs_stage0 739/0 达成
G 清单：已支持 20/20；最小 repro 21 例 canonical 接受 21、缺口 0 项；各层首错全部为 `-`
结果：stage1-frontend(L4_typecheck) 达成
```

### 2.2 canonical 全链（`bash tools/selfhost_asm_diff.sh build/lead/pyadamas tests/selfhost/asm_cases --canonical`）

```
selfhost lower canonical: pass=318 fail=0 ir_ok=318 runtime_ok=318 runtime_sampled=0 total_asm_lines=340411
```

318 = R39 的 316 + 本轮 2 例；**既有 316 例 IR/asm 逐字节不变**（全链一次通过），新增 2 例：

| 用例 | 覆盖 | 结果 |
|---|---|---|
| `tests/selfhost/asm_cases/str_split_basic.py` | `split(sep)` + for 迭代 + `len`；`split()` 无参；`"".split(sep)` 空接收者/空结果；`split(sep, 1)`；`split(None, 1)` | 1893 行 asm，IR+asm 逐字节，run-ok（CPython 一致） |
| `tests/selfhost/asm_cases/exc_value_str.py` | `str(异常值)` 存槽 + print；`"x: " + str(异常值)` 拼接 | 1243 行 asm，IR+asm 逐字节，run-ok |

### 2.3 零回归（同 stage0；本轮改动只碰 selfhost/ 与 tests/selfhost/）

```
bash tools/selfhost_e2e.sh      → pass=36 fail=0 skip=0 | neg pass=25 fail=0
bash tools/selfhost_io_e2e.sh   → e2e 10/10 | auto 10/10 | canonical 10/10 | neg 3/3 | stage0 10/10
bash tools/selfhost_ast_diff.sh → pass 734/734 (100.0%)；mismatch/desugar-gap/typecheck-gap/parse-error 全 0
bash tools/selfhost_check_diff.sh → agreement 872/872 (100.0%)：positive 755/755、negative 117/117、
                                   first-line 117/117、false-pos 0、false-neg 0
```

## 3. 未验证 / 风险 / 负结论

1. **`str.split` 子集面**：只支持 0/1/2 个位置实参；sep 必须是 `str` 或 `None` 字面量；不支持 rsplit/splitlines、
   关键字实参、metaclass 式 `maxsplit` 非字面量都可（m_arg_int 接受任意 int 表达式）但**未加 canonical 用例覆盖**。
   与既有 str 方法一致 fail-closed（`unsupported:` exit 2），不静默产错 asm。
2. **空分隔符**：`"abc".split("")` 两个实现都抛 ValueError，但异常文本/traceback 不同 → 不进 canonical run-ok 用例
   （run-ok 是 stage0 产物 stdout+stderr 与 CPython 逐字节比较）；本轮的「空串」用例覆盖的是空接收者（`"".split(",")`）。
3. **已知未建模的 IR 差**：声明在 `except` 体内的局部堆变量，stage0 会走 `slot_unknown`（出口 `pa_rc_dec_unknown`），
   pa lower 发 `pa_rc_dec` —— 逐字节口径差异；canonical 语料不覆盖该形态，L4 行为无影响（槽里始终是有效堆指针，
   `rc_dec` 语义安全）。对齐需要新建 slot_unknown 模型（本轮不做，属 L5 前的可选收尾）。
4. **native 后端未加 `str.split`**：`pa_compiler --mode=native` 的 `gen_method_call` 没有补；本轮验收走 canonical，
   e2e/io 用例不涉及 split → 无影响；native 下仍 fail-closed。
5. **未跑 `checkall --merge`**：本轮零 `src/`/`runtime/` 改动，`--merge` 分层只会命中 T0+T4；T4 的 selfhost 映射
   （lower/asm→canonical、typecheck→check）正是 §2.1–§2.3 已跑的全量 harness。构建 C++ 编译器属唯一构建者（lead）职责。
6. **`tools/selfhost_split_check.py` 未重跑**：它的基线是 R39 拆分前的 `6747e514`，用于证明「剥头拼回 == 拆分前」；
   本轮对两段的功能性新增必然使其不成立，属预期（段头顺序契约未改，§2.1 的拼合校验/分层验收覆盖当前一致性）。

## 4. 复现命令

```bash
bash tools/selfhost_stage1_frontend.sh --stage0 build/lead/pyadamas    # 全量 stage1 验收（~64s）
bash tools/selfhost_asm_diff.sh build/lead/pyadamas tests/selfhost/asm_cases --canonical   # canonical 318 例
bash tools/selfhost_e2e.sh build/lead/pyadamas                        # e2e 36+25
bash tools/selfhost_io_e2e.sh build/lead/pyadamas                     # io e2e 10+3
bash tools/selfhost_ast_diff.sh --stage0 build/lead/pyadamas          # ast 734
bash tools/selfhost_check_diff.sh --stage0 build/lead/pyadamas        # check 872
```

## 5. 下一堵墙

L5 = 把 `lower_base/lower_expr/lower_stmt` 与 `asm_parse/asm_analysis/asm_emit/asm` 段加进拼接（21k 行编译器）→
stage2 fixed-point（pa 编译器编译自身、产物再编译自身、输出逐字节一致）。本轮已为 L5 垫掉的两个形态：
`str.split`（lower 里大量使用的字符串处理原语）与 `str(异常值)`（诊断路径）。
