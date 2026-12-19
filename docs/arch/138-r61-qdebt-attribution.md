# 138 — R61 质量债归因：264 accepted 中 22 例 IR 不逐字节（只读分析）

> 轨：R61 qdebt（只读分析 + 文档）。基线 master `a38d6614`，worktree 分支 `r61-qdebt`。
> **不改编译器源码**（selfhost/src/runtime 全 0 改动）；唯一代码改动 = `tools/selfhost_corpus_gaps.py`
> 新增 `--qdebt` 只读报告段（默认路径行为不变，见 §7）。
> stage0 = 本 worktree 自建 `build/r61/pyadamas`（同 commit）；语料 = `tests/run` 748 例；
> 简化开关与 `tools/selfhost_asm_diff.sh --corpus` 完全同口径（NO_RA/FWD_*/LEN_CMP/IDX_FAST/
> RA_SLOTALIAS/EXIT_DEC_ELIDE=0、STR_INT_INLINE=1、I2S_RANGE=0、TYPE_TAGS=0）。

## 0. 结论（先读这段）

| 项 | 实测 |
|---|---|
| corpus accepted | **264/748**（stage0_skip 2、rejected 482） |
| accepted 且 IR 逐字节 | **242** |
| accepted 且 asm 逐字节 | **238** |
| **accepted 但 IR 不逐字节（本报告对象）** | **22** |
| 其中：IR 逐字节但 asm 不逐字节 | 4（已知项，见 §6，不在本报告 22 例内） |
| 22 例分族 | 推断类型差 **14** / rc 释放·记账差 **6** / lowering 形态（未建模运行期检查）**1** / lower 文本差 **1** |
| 差异引入阶段 | **22/22 在 `-O0` canonical 已存在** → 全部在 lower/typing 面，**不是优化器差异**；`--opt=pipe` 对 stage0 `ir -O2` 对拍：21/22 仍差、1 例（str_concat）pipe fail-closed |
| 可低成本清零 | **12 例**（§4 Top5 的 11 例 + 快赢 556）；其余 10 例随 B01/B02 推断根轨（§4） |
| C++ 侧需改 | **0**：22 例都能由 C++ 既有语义解释，均为 selfhost 侧对齐（推断或 lowering 形态/记账） |

一句话：22 例里 **没有一例是优化器/pass 的问题**，也没有一例需要改 C++ 参考实现；
**14 例是 stage0 typecheck 的「推断/收窄/洞填」没在 selfhost 侧复刻**，
**6 例是 lower 期所有权记账（rc）口径差**（其中 retain_elem 漏保留是真实泄漏），
**1 例是运行期健全性检查 pa_dyn_check 完全没发**（dyn_assign_type_check，是静默错值的正确性债，优先修），
**1 例是纯求值序/文本差**（556_re_pysig）。

## 1. 口径与复现

判定与 `tools/selfhost_asm_diff.sh --corpus` 同口径：

1. stage0 `ir -O0 <case>` 预筛（失败 = stage0_skip，不计缺口；本底 2 例 `340_exc_class_value.py`/`341_io_stringio.py`）；
2. `pa_compiler <case> <out> --mode=canonical`（lower → IR 文本 → asm 发射器）；退出非 0 = rejected；
3. 退出 0 = accepted；`<out>.s.ir`（pa 的 lower IR）与 stage0 `ir -O0` 逐字节比较；
4. IR 相同才继续比 `<out>.s` 与 stage0 `asm -O0`（因此 asm 计数只在 IR 逐字节的 242 里判定）。

一次跑出基数：

```bash
cd /src/luo-proj/.wt/r61-qdebt
bash tools/selfhost_asm_diff.sh build/r61/pyadamas --corpus tests/run
# => selfhost corpus scan: files=748 stage0_skip=2 accepted=264 ir_identical=242 asm_identical=238 rejected=482
```

22 例逐例差异形态（本报告 §2 机器部分）由本轮给 `tools/selfhost_corpus_gaps.py` 新增的只读
`--qdebt` 报告段复现（复用同口径扫描缓存 + 中间 IR，不重新判 accept）：

```bash
# ① 同口径全量扫描（stage0 ir 预筛 + pa canonical；落 scan.json 与 out/<case>.{ref.ir,s.ir}）
python3 tools/selfhost_corpus_gaps.py --stage0 build/r61/pyadamas \
    --work build/r61-qdebt-gaps --jobs 16 --rescan
# ② 22 例差异形态报告（只读；console + JSON + MD）
python3 tools/selfhost_corpus_gaps.py --qdebt --work build/r61-qdebt-gaps \
    --qdebt-json build/r61-qdebt-gaps/qdebt.json \
    --qdebt-md   build/r61-qdebt-gaps/qdebt.md
# => [qdebt] accepted=264 ir_identical=242 ir_diff=22
```

`--opt=pipe` 佐证（差异是否贯穿到 -O2）：

```bash
PA=build/r61-qdebt-gaps/pa_compiler
for c in $(python3 -c "import json;print(' '.join(x['file'][:-3] for x in json.load(open('build/r61-qdebt-gaps/qdebt.json'))['cases']))"); do
  $PA tests/run/$c.py /tmp/q2/$c.s --mode=canonical --opt=pipe 2>/tmp/q2/$c.err
  build/r61/pyadamas ir -O2 tests/run/$c.py > /tmp/q2/$c.ref.ir
  cmp -s /tmp/q2/$c.s.ir /tmp/q2/$c.ref.ir && echo "O2-SAME $c" || echo "O2-DIFF $c"
done
# 实测：21 例 O2-DIFF；str_concat_sso_boundary 的 pipe 在 asm 后端 fail-closed
#       （`unsupported call.rt: pa_dict_bump`，与 M2 剩余 asm 建模项同源，不影响 O0 归因）
```

## 2. 22 例总表

口径：`首差` = 两份 IR 文本（stage0 `ir -O0` vs pa canonical `.s.ir`）第一个 diff hunk；
`@N` = IR 里的源码行注记；`规模` = diff hunk 数 / 增行 / 删行 / 该 hunk 形态计数（形态见 §3 注）。
族缩写：**A=推断类型差**、**B=rc 释放·记账差**、**C=lowering 形态（未建模特性）**、**D=lower 文本差**。
归属：`typecheck` = selfhost 类型推断/refinement 层；`lower` = selfhost lower；`已知负结论` = 已登记不做/交接项。

| # | 文件 | 首差（@源码行） | 首差摘要（ref ⟶ mine） | 族 | 根因 | 归属 | 规模（hunks/+/-） |
|---|---|---|---|---|---|---|---|
| 1 | `145_collections_deque.py` | @6 | `pa_print_i64` ⟶ `pa_print_any` | A | deque 元素类型未进 pa 类型模型（`dq_elem_ty` 恒 unknown，自注"annotated deque[T] 未建模"）→ `d[i]`/`list(d)` 元素 unknown；另 deque `count/index/remove` 第 3 实参 kind 硬编码 `key_kind_of("unknown")=3`，stage0 用元素 kind（int=0） | typecheck + lower | 19 / +19 / -19 |
| 2 | `186_copy.py` | @17 | `const.int 3/2/2` ⟶ `1/1/0`（`pa_dict_new` kind/own），类型注记 `dict[unknown,unknown]` ⟶ `dict[str,int]` | A（裸容器注解） | `d: dict = {...}`：stage0 裸 `dict` 走 ann_unknown/fresh_hole 停在 `dict[unknown,unknown]`；pa 由字面量推 `dict[str,int]`（过度精确）→ kind/own 常量不同 | typecheck | 2 / +4 / -4 |
| 3 | `21_decorator.py` | 全局表 | `deco : func(func(int,int)->int)->func(int,int)->int` ⟶ `func(unknown)->unknown` | A（闭包/env 类型） | 嵌套函数/闭包签名与 env 捕获类型未进 pa：wrapper 里 `f(a,b)` 退化成 unknown 动态调用（`pa_any_arith`/`rc_temp_unknown`）；与 doc 133 §6 P1「env_slot 交接」同源 | typecheck（已知负结论/交接项） | 42 / +189 / -195 |
| 4 | `306_borrow_exc.py` | @8 | `pa_rc_dec_unknown(%17)` ⟶ `pa_rc_dec(%17)` | B | 异常对象（unknown kind）释放应按注册表 `dec_unknown`；pa 当普通堆值 `dec`（8 处） | lower | 8 / +8 / -8 |
| 5 | `330_type_tags_pprint.py` | @12 | ref `pa_rc_temp_take(%18)` 被删 | B | ① 容器字面量元素域 = unknown 时 stage0 仍发 `retain_elem`（fresh 堆→`temp_take`，非 fresh 堆→`rc_inc`），pa 只在 `is_heap(元素类型)` 时 retain；② 纯 Python 模块调用（`pymod_call`）对 unknown 形参不做 float 装箱（`pa_any_from_f64`+`temp_unknown`+mark/cleanup），pa 跳过 | lower | 17 / +151 / -157 |
| 6 | `372_pprint.py` | @13 | ref `pa_rc_temp_take(%19)` 被删 | B | 同 #5①（unknown 元素域 retain_elem 缺失，6 处 take + 5 处 inc）；另空 list 字面量 `"y": []` stage0 `list[unknown]` / pa `list[int]` | lower | 13 / +1 / -13 |
| 7 | `402_early_return_rc.py` | @12 | ref `load.slot s2; pa_rc_dec_unknown` 两条被删 | B | 循环内**早返回**出口漏槽释放：C++ 0.358 `fixup_early_releases` 按最终 slot_owned 给早退出口补 `dec_unknown`；pa 无该收尾（漏一份引用，语义等价但 RC 债） | lower | 1 / +0 / -2 |
| 8 | `420_loop_opt_copy_slot_bce.py` | 函数头 slots | `s3=unknown` ⟶ `s3=int` | A（槽类型状态机） | ① 注解 `r: int` 槽收到 unknown RHS 时 stage0 `store_slot` 把槽降级为 unknown 并按 unknown 槽 retain/dec 记账，pa 保持 int → 缺 `inc_unknown`/load 旧值/`dec_unknown`；② 形参前导 retain/释放删除的对齐 quirk：C++ `finalize_param_borrows` 匹配循环遇非堆形参即 break，其后堆形参（本例 `s2=list[int]`）保留入口 retain+出口 release，pa 逐形参独立判定把它删了 | lower + typecheck | 26 / +81 / -89 |
| 9 | `486_dict_bump.py` | 全局表 | `func(dict[str,int],…)` ⟶ `func(dict[unknown,unknown],…)` | A（推断/收窄） | 裸 `dict` 形参经 dict demand/体使用收窄（`d[k]=d.get(k,0)+delta`）在 stage0 得 `dict[str,int]`；pa 停在 `dict[unknown,unknown]` → 级联 rc 口径（`dec`/`dec_unknown`）与 call 直调性（stage0 因实参/形参 ABI 不同保留间接 `call`，pa `call.direct`） | typecheck | 86 / +362 / -299 |
| 10 | `488_cmp_bool_vec.py` | 函数头 slots | `s2=list[bool]` ⟶ `s2=list[int]` | A | `bs = []` + `bs.append(i%2==0)`：stage0 保留 bool 元素 kind 推 `list[bool]`；pa 把 bool 归并成 int 元素 | typecheck | 7 / +7 / -7 |
| 11 | `495_exception_semantics.py` | @113（编号漂移；首个语义差 @103） | `%53` ⟶ `%50`（差 3） | B（槽状态记账） | 同一槽多次赋值的类型**按写入点当时状态**记账：`x` 槽在 if/elif 链里 int→unknown 降级、后续 int 再升级；@103/@106 两个写点 stage0 按 unknown 槽口径发 `inc_unknown`+load 旧值+`dec_unknown`，pa 用静态最终类型 int 只发裸 `store`（并由此编号漂移 3） | lower | 31 / +114 / -122 |
| 12 | `498_unknown_dunder_eq.py` | 全局表 | `eq : func(list[P], unknown)` ⟶ `func(unknown, unknown)` | A（调用点反推） | 不标注形参按调用点实参反推：stage0 由 `eq([P(1)],[P(1)])` 把 `a` 推成 `list[P]`；pa 停 unknown → 调用形态差 | typecheck | 21 / +25 / -22 |
| 13 | `556_re_pysig.py` | @22 | `const.str #19` 先于 `#23` ⟶ `#23` 先于 `#19`；实参临时序不同 | D | `p.sub("Z", "ab abbb")` 的实参绑定求值序：stage0 =（string, count 默认, repl）；pa =（repl, string, count）。值相同，仅常量装载/临时编号序差 | lower | 1 / +4 / -4 |
| 14 | `558_deque_pysig.py` | @7 | `index.get … ; int` ⟶ `unknown`；`print_i64` ⟶ `print_any_repr` | A | 同 #1（deque 元素类型未建模 + count/index/remove kind 硬编码），本用例还含 `d.pop()` 返回 unknown + `rc_temp_unknown`、kind 3 vs 0 | typecheck + lower | 25 / +29 / -25 |
| 15 | `bare_list_annotation_hole.py` | 全局表 | `func(dict[str,list[int]])` ⟶ `func(dict[str,list[unknown]])` | A（洞填） | 嵌套裸容器 `d: dict[str, list]` 的洞在 stage0 由调用点 `fill_holes_recursive` 填成 `list[int]`；pa 不填（`list[unknown]`） | typecheck | 18 / +41 / -24 |
| 16 | `container_eq_dict_set.py` | 全局表 | `func(dict[str,str])` ⟶ `func(dict[unknown,unknown])` | A（推断/收窄） | 裸 `dict` 形参按体写点（`d['k']='v'`）收窄成 `dict[str,str]` 未复刻；另有 set/dict 槽类型差 | typecheck | 22 / +27 / -30 |
| 17 | `container_eq_tuple_arity.py` | @11 | `; tuple[unknown, ...]` ⟶ `; tuple[int, int]` | A（裸容器注解） | `a: tuple = (1,2)`：stage0 裸 `tuple` 注解停在 tuple[unknown]（ann_unknown），pa 由字面量推 tuple[int,int]（过度精确） | typecheck | 2 / +2 / -2 |
| 18 | `dyn_assign_type_check.py` | @10 | ref `const.int 2; const.int 0; pa_dyn_check(%3,2,0)` 三条被删 | C | `ys: list[Box] = xs`（Any→有标注容器）的运行期健全性检查（C++ 0.904 B1 `emit_dyn_assign_check`）**完全未建模**：错误元素类型不抛 TypeError（静默错值/段错误风险）→ 本报告唯一**正确性债**，非纯字节债 | lower | 4 / +16 / -21 |
| 19 | `hugepage_list.py` | 全局表 | `func(list[int])` ⟶ `func(list[unknown])` | A（推断/收窄） | 裸 `list` 形参按体使用/调用点收窄成 list[int] 未复刻 | typecheck | 20 / +33 / -30 |
| 20 | `str_concat_sso_boundary.py` | @102 | `pa_rc_inc(%545)` ⟶ `pa_rc_temp_take(%545)` | B（fresh 口径） | 容器元素写入的所有权交接 fresh 口径：stage0 只有注册为 fresh 的值可 take，`bin.add`（str 拼接）不在 fresh_vregs → 走 `retain_elem`=`rc_inc`；pa 把拼接结果当 fresh 直接 take（净引用数相同，IR/指令形态不同） | lower | 2 / +2 / -2 |
| 21 | `str_join_boundary.py` | 全局表 | `list[tuple[list[str], str]]` ⟶ `list[unknown]` | A（推断/收窄） | 模块级异构字面量列表 `cases = [([],""), …]` 经 for/元素使用推 tuple 元素域（stage0）未复刻 → 级联 index.get 元素 unknown、rc/打印形态差 | typecheck | 28 / +279 / -295 |
| 22 | `unknown_len_probe.py` | @29 | `list.new{} ; list[int]` ⟶ `list[unknown]` | A（typed literal） | 多态形参被 `sizeof([1,2,3])` 定型成 list[int] 后，空 list 字面量实参 stage0 按期望类型 list[int] 定型；pa 空 list 元素域 unknown | typecheck | 1 / +1 / -1 |

## 3. 分族统计

### 3.1 主族

| 族 | 例数 | 占比 | 例 | 一句话特征 |
|---|---|---|---|---|
| **A 推断类型差** | **14** | 63.6% | 145, 186, 21, 420, 486, 488, 498, 558, bare_list, container_eq_dict_set, container_eq_tuple_arity, hugepage, str_join, unknown_len | stage0 的推断/收窄/洞填/类型模型没在 selfhost 侧复刻（或复刻得过度精确/过度宽松） |
| **B rc 释放·记账差** | **6** | 27.3% | 306, 330, 372, 402, 495, str_concat | 指令序列/所有权记账口径不同（含 2 处真实漏 retain、1 处漏 early-return release） |
| **C lowering 形态（未建模）** | **1** | 4.5% | dyn_assign | C++ lower 的整条运行期检查指令（`pa_dyn_check`）未发射 |
| **D lower 文本差** | **1** | 4.5% | 556 | 值相同，仅实参求值序/常量装载序不同 |

### 3.2 A 族细分（14）

| 子族 | 例数 | 例 | 说明 |
|---|---|---|---|
| A1 裸容器注解口径（ann_unknown / 洞填） | 3 | 186, container_eq_tuple_arity, bare_list | stage0 对裸 `dict`/`tuple` 注解停在 unknown（ann_unknown 早退、嵌套洞由调用点 fill），pa 或按字面量过度精确、或不填洞 |
| A2 推断/收窄未复刻 | 7 | 486, 498, container_eq_dict_set, hugepage, str_join, unknown_len, 488 | dict demand、调用点形参反推、异构字面量、typed literal、bool 元素 kind |
| A3 类型模型缺失 | 3 | 145, 558, 21 | `deque[T]` 元素域、闭包/env 捕获类型未进 pa 类型模型（前者文件内自注"未建模"，后者与 doc 133 §6 交接项同源） |
| A4 槽类型升级/降级状态机 | 1 | 420 | 注解 int 槽收 unknown 后降级 unknown（并改变 rc 记账与形参前导删除对齐） |

### 3.3 归属（建议修复落点）

| 归属 | 例数 | 例 | 备注 |
|---|---|---|---|
| `typecheck`（selfhost 推断/refinement 层） | 13 | 186, 145, 486, 488, 498, 558, bare_list, container_eq_dict_set, container_eq_tuple_arity, hugepage, str_join, unknown_len, 420(部分) | 集中在 B01/B02 推断根轨；A1 小簇可先单点对齐 |
| `selfhost lower` | 9 | 306, 330, 372, 402, 495, 420(部分), dyn_assign, 556, str_concat | 记账/形态/求值序；其中 dyn_assign 是正确性债 |
| `已知负结论`（不在本轮清） | 1 | 21 | env_slot/闭包捕获类型交接（doc 133 §6 P1 同源） |
| `C++ lower`（需改 C++ 参考实现） | **0** | — | 22 例均可由 C++ 既有语义解释 |

> 注：行为判定「首差」在 IR 文件序上；部分用例（如 495）第一个 diff 是编号漂移，
> 其**因果首个语义差**在更后的源码行（表中已注明）。

## 4. 可清零优先级（Top5 + 快赢）

排序原则：①先修正确性债（静默错值 > 泄漏 > 纯字节差）；②单位工作量清零例数；③不依赖未就绪前置。

| 优先级 | 修复项 | 清零例 | 落点 | 估工 | 说明 |
|---|---|---|---|---|---|
| **P0** | **`pa_dyn_check` 运行期健全性检查**（Any→有标注容器赋值，C++ 0.904 B1 `emit_dyn_assign_check`；含 list[类] 的按类 id 检查与 list[堆元素] 的 kind=4 检查） | 1（dyn_assign） | selfhost lower（赋值目标 `assign_to`） | S/M | **正确性债**：当前错类型不抛 TypeError，会静默错值/段错误；先修是避免 M1 验收把「能编译」当「对」 |
| **P1** | **rc 口径四连**：异常值 `dec_unknown`（306）、早返回出口补 release（402，C++ 0.358）、槽状态按写入点记账（495）、`bin.add` 不 fresh→inc（str_concat） | 4 | selfhost lower | S×4 | 互不依赖，都是 C++ 已修分支的复刻；风险低 |
| **P2** | **容器字面量 unknown 元素域 retain_elem**（fresh→`temp_take`/非 fresh→`rc_inc`）+ 空 list 字面量元素域 + `pymod_call` unknown 形参 float 装箱 | 2（330/372） | selfhost lower（`gen_dict_literal`/`gen_list_literal`/`retain_elem`/`pymod_call`） | S/M | 漏 retain 是**真实引用泄漏**；330/372 各需「retain_elem + 1 小项」两处才逐字节 |
| **P3** | **deque 元素类型建模**（TyKind::Deque 的 sub 进 pa 类型表）+ `count/index/remove` 第 3 参改用元素 kind | 2（145/558） | typecheck 类型表 + selfhost lower（`dq_elem_ty`/`dq_meth_gen`） | M | 文件内已自注「annotated deque[T] 未建模」；清完后 145/558 两例应逐字节（C++ 侧 deque 元素的其它 ABI 细节如仍缺，可能留新项） |
| **P4** | **裸容器注解口径对齐**（`dict`/`tuple` 裸注解 → unknown 域，按 stage0 ann_unknown 口径；与嵌套洞填的差别） | 2（186/container_eq_tuple_arity） | typecheck（annotation/typecheck_sig 对齐） | S | 注意方向：186/tuple 是 **pa 过度精确**，不要反过来放宽其它用例 |
| 快赢 | re.Pattern.sub 实参绑定求值序（#23→#19→const0 对齐 stage0 的 string→default→repl） | 1（556） | selfhost lower（`lower_re`/方法表） | S | 纯文本/编号差，零语义风险 |

**合计可低成本清零 12 例**（P0 1 + P1 4 + P2 2 + P3 2 + P4 2 = 11，加快赢 556）。
其余 **10 例**（21、420、486、488、498、bare_list、container_eq_dict_set、hugepage、str_join、unknown_len）
**不是单点小修**：它们是 stage0 的推断/收窄能力（B01/B02 根轨）在 selfhost 侧的缺口，
按 doc 134 的 R61 路线随 `B01 unknown/类型洞根轨`、`B02 注解形态` 逐批收敛；不建议为字节差专门放宽类型。

## 5. 逐例证据（首差 IR 片段）

以下片段均为 `-O0` canonical IR（左 ref = stage0 `ir -O0`，右 mine = pa `.s.ir`），只摘首差附近，便于核对。

### 5.1 A 族（14）

**1) 145_collections_deque（A，typecheck+lower）**
```
@6  ref : _ = call.rt pa_print_i64(%31)        ; @6
    mine: _ = call.rt pa_print_any(%31)        ; @6     # d[0] 元素类型 unknown
@7  ref : %45 = const.int 0  ; int @7                  # pa_deque_count 第3参 kind=0（int 元素）
    mine: %45 = const.int 3  ; int @7                  # 硬编码 unknown kind=3
@9  ref : %76 = index.get %65[%75]  ; int @9           # list(d) 元素 int
    mine: %76 = index.get %65[%75]  ; unknown @9
```
根因：stage0 的 `collections.deque` 类型携带元素域（`TyKind::Deque` 的 sub，打印时不显示）；
pa 类型表只有字符串 `collections.deque`，`selfhost/lower_native.py:1076-1078 dq_elem_ty()` 恒返回 unknown，
注释亦写「annotated deque[T] 未建模」。次级项：`dq_meth_gen` 里 count/index/remove 第 3 实参
`key_kind_of("unknown")=3` 为硬编码。

**2) 186_copy（A/裸容器注解，typecheck）**
```
@17 ref : %37/%38/%39 = const.int 3/2/2        # pa_dict_new(key_kind=3,key_own=2,val_own=2)
    mine: %37/%38/%39 = const.int 1/1/0        # 由 dict[str,int] 推得 (str,own,int-own)
    ref  ; dict[unknown, unknown] @17   vs  mine ; dict[str, int] @17
```
根因：源码 `d: dict = {"a": 1}`；stage0 裸 `dict` 注解走 ann_unknown（`annotation_spells_any`）停在
`dict[unknown,unknown]`，literal 的静态类型不覆盖注解；pa 的 `gen_dict_literal` 用 `expr_type(字面量)`
得 `dict[str,int]`，进而 kind/own 常量不同。

**3) 21_decorator（A/闭包 env，typecheck，已知负结论）**
```
global g0 deco : func(func(int,int)->int) -> func(int,int)->int   (ref)
            vs : func(unknown) -> unknown                        (mine)
func f2 wrapper_2(...):
  ref : %3 = field.get %2+16 ; list[func(int,int)->int]  → %8 = call %5(%6,%7) ; int
  mine: %3 = field.get %2+16 ; list[unknown]             → 动态调用 + pa_any_arith/rc_temp_unknown
```
根因：闭包捕获变量（cell/env 槽）的类型未进 canonical lower 的 IR 模型（doc 133 §6 P1 的 env_slot
交接项同源）。判负到 B01/B09 交接，不在本轮清。

**4) 420_loop_opt_copy_slot_bce（A/槽状态机，lower+typecheck）**
```
ref  slots: s3=unknown   ; store.slot s3 走 inc_unknown/load-old/dec_unknown
mine slots: s3=int       ; store.slot s3 裸 store（缺 3 类指令）
ref  entry: %3 = load.slot s2 ; rc_inc(%3)      # 形参 s2(list[int]) 保留入口 retain/出口 release
mine entry: （无）                               # pa 逐形参独立判定把它删了
```
根因：① `r: int = fn(a,1)`（注解 int、RHS unknown）stage0 store_slot 把槽降级 unknown；
② C++ `finalize_param_borrows`（src/lower/impl_slots.cpp:446-468）的匹配循环遇到非堆形参
（`s1:unknown`）即 break，于是其后的 `s2:list[int]` 保留入口 retain/出口 release；pa 的实现没有该对齐 quirk。

**5) 486_dict_bump（A/推断收窄，typecheck）**
```
ref  global g0 bump_fixed : func(dict[str, int], str, int, int) -> None
mine global g0 bump_fixed : func(dict[unknown, unknown], str, int, int) -> None
@47  ref : %38 = call %33(...)          # 实参/形参 ABI 不同 → 保留间接 call
     mine: %38 = call.direct f1(...)
```
根因：裸 `dict` 形参经 dict demand/体使用（`d[k]=d.get(k,0)+delta`）收窄成 `dict[str,int]` 未复刻；
级联 rc 口径与 call 直调性。

**6) 488_cmp_bool_vec（A/推断，typecheck）**
```
ref  slots: s2=list[bool] ; %2 = list.new{} ; list[bool]
mine slots: s2=list[int]  ; %2 = list.new{} ; list[int]
```
根因：`bs = []` + `bs.append(i % 2 == 0)`：stage0 保留 bool 元素 kind；pa 把 bool 归并成 int。

**7) 498_unknown_dunder_eq（A/调用点反推，typecheck）**
```
ref  global g3 eq : func(list[P], unknown) -> bool
mine global g3 eq : func(unknown, unknown) -> bool
```
根因：`def eq(a, b) -> bool: return a == b` 不标注；stage0 由调用点 `eq([P(1)],[P(1)])` 反推 a=list[P]。

**8) 558_deque_pysig（A，同 145）**
```
@7  ref : %32 = index.get %21[%31] ; int     → pa_print_i64
    mine: %32 = index.get %21[%31] ; unknown → pa_print_any_repr
@11 ref : %94 = pa_deque_pop(%93) ; int
    mine: %94 = pa_deque_pop(%93) ; unknown + pa_rc_temp_unknown
```

**9) bare_list_annotation_hole（A/洞填，typecheck）**
```
ref  global g7 nested_container : func(dict[str, list[int]]) -> int
mine global g7 nested_container : func(dict[str, list[unknown]]) -> int
```
根因：`def nested_container(d: dict[str, list]) -> int`；stage0 由调用点 `fill_holes_recursive` 填洞成 list[int]，pa 不填。

**10) container_eq_dict_set（A/推断收窄，typecheck）**
```
ref  global g0 dict_via_param : func(dict[str, str]) -> None
mine global g0 dict_via_param : func(dict[unknown, unknown]) -> None
```
根因：`def dict_via_param(d: dict): d['k'] = 'v'` 的体写点收窄（dict demand）未复刻。

**11) container_eq_tuple_arity（A/裸容器注解，typecheck）**
```
@11 ref : %4 = tuple.new{%2, %3}  ; tuple[unknown, ...]
    mine: %4 = tuple.new{%2, %3}  ; tuple[int, int]
```
根因：`a: tuple = (1,2)`；stage0 裸 tuple 注解停在 unknown（ann_unknown），pa 从字面量过度精确。

**12) hugepage_list（A/推断收窄，typecheck）**
```
ref  global g2 count_one : func(list[int]) -> int
mine global g2 count_one : func(list[unknown]) -> int
```
根因：`def count_one(xs: list) -> int` 裸 list 形参按体使用/调用点收窄未复刻。

**13) str_join_boundary（A/推断收窄，typecheck）**
```
ref  global g1 cases : list[tuple[list[str], str]]
mine global g1 cases : list[unknown]
```
根因：模块级 `cases = [([], ""), …]` 的异构字面量经 for/元素使用推元素域未复刻。

**14) unknown_len_probe（A/typed literal，typecheck）**
```
@29 ref : %22 = list.new{}  ; list[int]
    mine: %22 = list.new{}  ; list[unknown]
```
根因：`sizeof` 被 `sizeof([1,2,3])` 定型成 list[int] 后，`sizeof([])` 的空 list 实参 stage0 按期望类型定型。

### 5.2 B 族（6）

**15) 306_borrow_exc（B，lower）**
```
@8 ref : _ = call.rt pa_rc_dec_unknown(%17)   ; 8 处
   mine: _ = call.rt pa_rc_dec(%17)
```
根因：异常对象 static kind 为 unknown，释放必须走注册表 dec_unknown；pa 当普通堆值 dec。

**16) 330_type_tags_pprint（B，lower）**
```
@12 ref : _ = call.rt pa_rc_temp_take(%18)          # dict[str,unknown] 元素 retain_elem
@18 ref : %101 = call.rt pa_any_from_f64(%95) ; unknown   # pprint.pprint(2.5) 形参 unknown → 装箱
          _ = call.rt pa_rc_temp_unknown(%101)
    mine: %101 = call %94(%95, …)                   # 直接传裸 float（未装箱）
```
根因：①容器字面量元素域 unknown 时 stage0 仍 retain_elem（本例 fresh 堆→take）；②`pymod_call` 的
Pass A3 对 `params[i]=="unknown"` 跳过 coerce，漏 float→unknown 装箱（含 mark/cleanup 作用域）。

**17) 372_pprint（B，lower）**
```
@13 ref : _ = call.rt pa_rc_temp_take(%19)    # 6 处 take + 5 处 rc_inc（unknown 元素域）
    mine: （缺）
    ref  ; list[unknown] @13    vs  mine ; list[int] @13   # 空 list 字面量元素域
```

**18) 402_early_return_rc（B，lower）**
```
@12 ref : %43 = load.slot s2  ; unknown
          _ = call.rt pa_rc_dec_unknown(%43)
    mine: （缺 2 条）
```
根因：循环内早返回出口漏槽释放（C++ 0.358 `fixup_early_releases` 未复刻）。

**19) 495_exception_semantics（B，lower）**
```
@103 ref : %17 = index.get … ; unknown
           _ = call.rt pa_rc_inc_unknown(%17)
           %18 = load.slot s2  ; unknown
           store.slot s2, %17
           _ = call.rt pa_rc_dec_unknown(%18)      # 槽降级状态下的 unknown 槽口径
    mine : store.slot s2, %17                      # 只发裸 store
```
根因：x 槽在 if/elif 链中 int→unknown→int 多次升级/降级；写入点 @103/@106 当时槽=unknown，
stage0 按 unknown 槽口径记账，pa 用静态最终类型 int 只发裸 store（并导致后续编号差 3）。

**20) str_concat_sso_boundary（B，lower）**
```
@102 ref : _ = call.rt pa_rc_inc(%545)          # bin.add 结果不在 fresh_vregs → retain_elem=inc
     mine: _ = call.rt pa_rc_temp_take(%545)    # 当作 fresh 直接 take
```
根因：fresh 口径差（净引用数相同，IR/指令形态不同）。

### 5.3 C/D 族（2）

**21) dyn_assign_type_check（C，lower；正确性债）**
```
@10 ref : %4 = const.int 2  ; int
          %5 = const.int 0  ; int
          _ = call.rt pa_dyn_check(%3, %4, %5)   # list[Box] 元素按类 id 检查
    mine: （整体缺失）
```
根因：`ys: list[Box] = xs`（xs: Any）的动态赋值健全性检查未建模（C++ 0.904 B1
`Lowerer::emit_dyn_assign_check`，src/lower/expr_assign_target.cpp:463）。当前 `take(bad)` 不抛 TypeError，
而是静默错值——**这是 22 例里唯一的正确性债**。

**22) 556_re_pysig（D，lower）**
```
@22 ref : %208=const.str #19 ; %209=const.int 0 ; %210=const.str #23
          %211 = call.rt pa_re_sub(%207, %210, %208, %209)
    mine: %208=const.str #23 ; %209=const.str #19 ; %210=const.int 0
          %211 = call.rt pa_re_sub(%207, %208, %209, %210)
```
根因：`p.sub("Z", "ab abbb")` 实参绑定求值序 stage0=(string, count 默认, repl) vs pa=(repl, string, count)；
按值语义相同，只是常量装载/临时编号序不同（各 1 hunk 4 行）。

## 6. 负结论与边界（不要在 R61 清零时误伤）

1. **22 例全部在 -O0 已差**：不是优化器/`--opt=pipe` 引入；不要用「关掉/绕开某 pass」来清零。
2. **C++ 参考实现不改**：22 例的 ref 形态都能由 C++ 既有语义解释（包括 420/495 的槽类型升级/降级怪形、
   420 的形参前导对齐 quirk）。判据是逐字节复刻，不是「改得更合理」。
3. **两处必须复刻的 stage0 怪形**（实现时容易想当然"修正"）：
   - 420：`slots:` 头声明的槽类型与个别 `load.slot` 注记类型可以不一致（槽在降级期间写入）；
   - 495：同一槽按**写入点当时**类型记账，不能只用静态最终类型。
4. **4 例 IR 逐字节但 asm 不逐字节**（本报告 22 例之外）：`threading_lock.py`、`unknown_leaf_probe.py`、
   `with_lock.py`、`with_stringio.py`。根因已由 doc 134 §6 登记：pa 的 `module_has_unknown_vreg` 过近似，
   缺 1 行 `call pa_disable_unknown_index`。建议 R61 另一轨单点清理（S）。
5. **已知模型缺口不等本轮**：deque 元素类型（145/558）文件内自注未建模、闭包 env_slot 交接（21，doc 133 §6 P1）——
   被本报告列为可清零项（P3）与判负项（#3），但都不应通过放宽类型检查来「绕过」。
6. **不建议的修法**：为 IR 字节差放宽 `expr_type`/`unsup`（会把「静默错值」伪装成「字节相同」）；
   本报告 14 例推断差的正确方向是补 stage0 的推断/收窄/洞填，而不是让 pa 也停在 unknown。

## 7. 本轮产物与 0 代码改动声明

- 新增：`docs/arch/138-r61-qdebt-attribution.md`（本文）。
- 修改：`tools/selfhost_corpus_gaps.py` **只增报告段** `--qdebt/--qdebt-json/--qdebt-md`（+`import re`；
  既有默认路径、输出、判定口径全部不变；该文件属 tools 非 selfhost harness，闸门只命中 T0）。
- selfhost/src/runtime/tests/stdlib **0 改动**；`git diff --name-only` 只含上述两个文件。
- 验证（本 worktree 实测）：
  - `bash tools/selfhost_asm_diff.sh build/r61/pyadamas --corpus tests/run` → accepted=264 / ir_identical=242 / asm_identical=238（与 doc 136 §0 一致）；
  - `python3 tools/selfhost_corpus_gaps.py --qdebt --work build/r61-qdebt-gaps --qdebt-json … --qdebt-md …` → `accepted=264 ir_identical=242 ir_diff=22`（逐例 hunk/首差见 §2 机器表）；
  - `PYADAMAS_BIN=build/r61/pyadamas bash tools/checkall.sh --merge` → **PASS**（T0；build/suite 242/difftest 173/check_size/binary_size/win64/mn 全过，avx512 SKIP；`--merge --plan` 确认只有 T0，`tools/selfhost_corpus_gaps.py` 属 tools/* 不触发 difftest/T4；worktree 里 `build/lead` 为 `build/r61` 的软链只为满足 checkall 默认路径）。

## 8. 已知局限

- 首差摘要取 IR 文件序第一个 diff hunk；编号漂移类（21/486/495/str_join）的 hunk 数/形态计数
  （`qdebt.md` 的 `number=`/`structural=`）会被编号错位放大，只用于「规模感」，**归因以本文 §5 的语义片段为准**。
- `--qdebt` 形态计数是文本启发式（type/number/rc/structural），不替代人工归因；
  逐例 JSON 里保存了每个 hunk 的前 8 行 ref/mine 原文，可复核。
- 复现基于本机（同 commit 自建 stage0 + pa_compiler）；不同构建的 stage0 若改动 lower 形态，
  22 例的差异内容可能漂移（数量本身由 `selfhost_asm_diff.sh --corpus` 重新判定）。

