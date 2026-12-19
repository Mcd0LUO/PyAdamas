# R44 corpus1：tests/run canonical 缺口桶、掩蔽分析与路线图

> 归档：原 `docs/r44-corpus-gaps.md`（2026-12-18 归档）。当前文档入口见 [docs/index.md](../index.md) 与 [docs/testing.md](../testing.md)。

> 角色：R44 并行冲刺 corpus1（只读分析 + 工具 + 文档；**未改 selfhost/、未改编译器、未改 tests/**）。
> 基线：master `72e5bb81`；R43 splitall 合并后已同步到 master `805113a3`（manifest 22 段拼接；accepted/IR/asm 复测仍为 38/33/31）。工具：`tools/selfhost_corpus_gaps.py`。
> 自动生成报告：`build/r44-corpus-gaps/report.md` / `report.json` / `report.tsv` / `repro/repro.md`（均在 gitignore 的 build/ 下）。

## 0. 结论先行（TL;DR）

1. **口径**：739 文件 = accepted 38（IR 逐字节 33、asm 逐字节 31）+ rejected 699 + stage0_skip 2。
2. **归因**：699 个 rejected 首错全部归入 27 个能力桶（未归因 0）；其中 construct 类强证据桶的机械核对率 **522/526 = 99.2%**。
3. **首错 ≠ 可修面**：桶间掩蔽很重（见 §3）。例如 B02 注解形态的 107 例里，62 例同文件还有内建函数调用面、51 例还有容器类型面、43 例还有 str/bytes 方法面、32 例还有缺注解/inference 面。**只补 annotation 形状不能把这 107 例变成 accepted**。
4. **首批建议不是简单取 score 前 5**（score 前 5 = B02/B04/B03/B15/B17），而是按「同一能力域合批 + 依赖顺序」：
   - 网关组：**B03 from-import + B04 import 模块**（220 首错；同一张 stdlib 模块/成员表）
   - 推断组：**B02 注解形态 + B01 缺注解/返回**（156 首错；同一个 unknown 类型/推断能力域）
   - 类型面入口：**B15 容器类型面 + B14 str/bytes 方法面**（54 首错，且 idiom_all 287/270，跨桶影响最大）
   单门乐观上界：38 → 365（+B03+B04+B02）→ 420（+B15）→ 451（再 +B01）；**这是假设每例只有一道门的上界，真实值必须每阶段用本工具复测 accepted/IR，不能预先承诺 150+/300+**。
5. **负结论**：
   - 不建议先做 B17（print/repr，score 第 5）：其中 13/18 例同文件撞 B15、12/18 撞 B14、8/18 撞 B13，单独做几乎不产出 accepted。
   - B21 C 互操作（26 例）+ B26 语言扩展（3 例）是 pyadamas host 扩展（cimport/struct/ptr、go/vthread、t-string），**不是 Python 语义**；若生产化目标是纯 Python 语料，建议口径分母改为 708，并把这两桶明确 out of scope。
   - 修正 accepted 的 5 例 IR 不逐字节 + 2 例 asm 不逐字节属于**正确性 bug 面**，优先级高于扩语料（见 §6）。

## 1. 方法与可复现

```bash
# 全量扫描 + 报告（约 3.3s 首跑；复跑约 1.8s）
python3 tools/selfhost_corpus_gaps.py --stage0 build/lead/pyadamas \
    --md build/r44-corpus-gaps/report.md --json build/r44-corpus-gaps/report.json \
    --tsv build/r44-corpus-gaps/report.tsv --audit
# 只重跑桶规则（复用 scan.json，约 1.7s）
python3 tools/selfhost_corpus_gaps.py --stage0 build/lead/pyadamas --classify-only --audit
# 单文件归因（首错/桶/机械证据/候选源行）
python3 tools/selfhost_corpus_gaps.py --stage0 build/lead/pyadamas --explain tests/run/113_qsort.py
# 每桶最小 repro 自动验证（24 只，当前 24/24）
python3 tools/selfhost_corpus_gaps.py --stage0 build/lead/pyadamas --repro
```

- 判定与 `tools/selfhost_asm_diff.sh --corpus` **同口径**：固定 -O0 简化开关；stage0 `ir -O0` 预筛；pa_compiler `--mode=canonical`；IR/asm 逐字节比较。
- pa_compiler 的拼接源 = `tools/selfhost_manifest.py --emit compiler`（R43 splitall 后唯一来源；canonical = parser+asm+lower+pc 共 22 段。工具**不内置**拼接列表，拆段/重排自动跟随），再 `stage0 build -O1` 构建并缓存于 `build/r44-corpus-gaps/`（`--pa-compiler` 可复用外部产物，`--rebuild` 强制重建）。
- 首错 = pa_compiler stderr 第一条非空行（去 `pa_compiler: ` / `pa_compiler: unsupported: ` 前缀），数字规范化为 N 后按 `RULE_ORDER` 规则表匹配（顺序敏感，首个命中）。
- **实测耗时**（本机，8 jobs，loadavg≈10）：splitall 后首跑总墙钟 **3.37s**（stage0 progcache 命中时拼接编译 0.1s；全新源码冷编译 5.2–7.8s，视负载）；冷编译时首跑总墙钟 ≈7.4s；scan 墙钟 **1.38–1.43s**（stage0 ir 累计 4.8–5.0s / pa_compiler 累计 4.9–5.2s，平均 13–14ms/例）；复跑/生成报告总 **1.78s**；`--classify-only` ≈1.7s。与拆段前（3.32s / 1.39s / 1.75s）持平，无实质退化。
- 缓存 key = stage0 sha16 + pa_compiler sha16 + 语料 (文件名,大小,mtime)；tests/run 变动会自动重扫。

## 2. 全量缺口桶表（按 用例数/工作量 排序）

列：`count`=首错归入该桶的 rejected 数；`cum`=按此顺序修完的 accepted **乐观上界**（单门假说，仅用于排序对比）；`effort`=相对工作量 S/M/L/XL（权重 1/2/4/8）；`ev`=机械归因核对率（桶对应 AST 构造是否真出现在该文件）；`idiom_all`=该构造在**全部** rejected 文件中出现次数（跨桶潜在影响面）。

| # | 桶 | 需要补的 selfhost 能力 | count | cum | effort | score | ev | idiom_all |
|---|---|---|---|---|---|---|---|---|
| 1 | B02 注解形态 | ann_ty 只认 int/bool/str/float/bytes/u64/big/list/dict/tuple/类；需补裸内建名（object/list/tuple/dict/set/Any）、union（X 或 None）、Optional/Callable/Generator 等 Subscript、前置引用字符串。Any/object 实为 unknown 类型建模（与 B01 耦合） | 107 | 145 | L | 26.8 | 102/103 | 289 |
| 2 | B04 import 模块 | stdlib 模块/成员表：import X 名字声明 + 模块属性/调用的静态类型与 rt 调用映射（os/math/re/json/... 及 pyadamas 的 net/linalg） | 179 | 324 | XL | 22.4 | 173/173 | 243 |
| 3 | B03 from-import | 模块成员声明表：stage0 IR 里 from-import 只登记全局（无 import IR），调用点直接发射 pa_<mod>_<fn>；dataclasses 已特判，其余全 fail-closed | 41 | 365 | M | 20.5 | 41/41 | 103 |
| 4 | B15 容器类型面 | 容器类型/注解白名单窄（dict 值只允许 int/bool/str/类；list 元素不含 u64/bytes/big/set；空 dict/异构字面量需推断）；按 stage0 容器类型矩阵补齐 | 37 | 402 | L | 9.2 | 34/37 | 270 |
| 5 | B17 print/repr 类型面 | print 只支持标量与部分容器；需补 print(None)/list/dict、repr/round big、sorted(list[str]/list[类])、sum(list[float]) | 18 | 420 | M | 9.0 | 8/18 | 114 |
| 6 | B14 str/bytes 方法面 | method_ret_ty 只覆盖部分方法；补 rsplit/get/format/index/translate/codec 等返回类型与 rt 调用 | 17 | 437 | M | 8.5 | 17/17 | 287 |
| 7 | B06 类体/类对象特性 | 类体内非 AnnAssign/FUNCDEF 语句、类装饰器、字段默认值、只作类型对象出现（need_class_obj）的类、field 目标 | 31 | 468 | L | 7.8 | 30/31 | 62 |
| 8 | B05 类继承 | prescan 对继承直接 fail-closed；需复刻 stage0 的单/多继承字段拼接、方法 thunk、虚调用守卫 | 26 | 494 | L | 6.5 | 26/26 | 45 |
| 9 | B16 迭代协议面 | for 只接受 range/list/str/bytes/同构 tuple/dict；需补异构 tuple、dict 视图、list[tuple] 解包、生成器表达式 | 25 | 519 | L | 6.2 | 7/25 | 62 |
| 10 | B01 缺注解形参/返回 | lower 是「全注解驱动」，语料是 stage0 推断风格；需把 selfhost/typecheck 推断接进 canonical lower，或建模 unknown 槽 | 49 | 568 | XL | 6.1 | 40/40 | 171 |
| 11 | B13 内建/函数值调用面 | expr_type CALL 白名单窄；range() 仅 for 头部，range 对象/zip/enumerate/min/max/next/dict()/getattr 等作值即 fail-closed | 24 | 592 | L | 6.0 | 23/24 | 318 |
| 12 | B12 函数签名特性 | 默认值求值、关键字实参绑定、kwonly、*args/**kwargs | 21 | 613 | L | 5.2 | 20/20 | 141 |
| 13 | B18 运算/转换矩阵 | str*int、binary op on non-int、comparison、augassign rhs、容器 coerce 提升等显式类型要求 | 15 | 628 | L | 3.8 | 6/14 | 30 |
| 14 | B21 C 互操作 | cimport/struct/ptr/union/array 与 C ABI（host 扩展，建议 out of scope 或单独立项） | 26 | 654 | XL | 3.2 | 26/26 | 50 |
| 15 | B07 async/await | 协程/挂起 IR 形态（vthread/挂起点） | 21 | 675 | XL | 2.6 | 21/21 | 31 |
| 16 | B10 推导式/lambda/集合字面量 | LC/SCGE/lambda/set 的表达式级 lowering | 10 | 685 | L | 2.5 | 9/10 | 71 |
| 17 | B22 语句特性 | match、del、切片赋值目标（LABELED）、非名字 for/多目标赋值 | 10 | 695 | L | 2.5 | 10/10 | 50 |
| 18 | B20 类字段隐式推断 | self.x = None 等字段的 unknown join 推断 | 9 | 704 | L | 2.2 | 8/9 | 12 |
| 19 | B11 f-string 转换 | FormattedValue 的 !r/!s/!a 分支（JoinedStr 已支持） | 2 | 706 | S | 2.0 | 2/2 | 4 |
| 20 | B29 sys/time 成员面 | sys.float_info/recursionlimit、time.localtime/struct_time 等 | 3 | 709 | M | 1.5 | n/a | 0 |
| 21 | B09 嵌套函数/闭包 | 闭包提升为堆函数 + 捕获变量布局（macro 级改动） | 11 | 720 | XL | 1.4 | 10/10 | 34 |
| 22 | B08 生成器 yield | 生成器帧/挂起语义 IR 形态 | 9 | 729 | XL | 1.1 | 9/9 | 55 |
| 23 | B19 名字解析缺口 | infer_targets 未覆盖的绑定形态（残余 2 例，多已 refine 到 B24/B25/B23/B21） | 2 | 731 | L | 0.5 | n/a | 0 |
| 24 | B24 多目标/解包赋值 | 元组/列表解包赋值的目标类型推断（首错 refinement 自 unknown name） | 1 | 732 | M | 0.5 | 1/1 | 22 |
| 25 | B28 未建模常量 | complex/imaginary 字面量：lower 内 int() 抛 ValueError（应 fail-closed 规范化） | 1 | 733 | M | 0.5 | n/a | 0 |
| 26 | B26 语言扩展 | go/vthread、t-string（PEP 750）、定宽 int 别名（host 扩展，建议 out of scope） | 3 | 736 | XL | 0.4 | 2/3 | 48 |
| 27 | B23 异常控制流 | finally 中 early exit / 跨异常区 break-continue（landing pad 链） | 1 | 737 | L | 0.2 | 1/1 | 13 |

合计：非空桶 27 个、未归因 **0**；`cum` 末值 737 = 38 accepted + 699 rejected。

## 3. 掩蔽分析（为什么首错排序不等于修复顺序）

工具对每个首错桶统计「同文件还命中哪些桶的构造」（`cooccur`，见 `--md` 输出与 console 首桶行）：

| 首错桶 | 同文件还命中的桶（前 6） |
|---|---|
| B02 注解形态（107） | B13×62, B15×51, B14×43, B01×32, B04×20, B17×16 |
| B04 import（179） | B14×78, B12×73, B15×50, B13×48, B03×35, B17×33 |
| B03 from-import（41） | B14×14, B13×10, B02×9, B15×9, B12×7, B01×5 |
| B15 容器面（37） | B14×26, B13×21, B02×14, B01×10, B16×10, B17×9 |
| B01 缺注解（49） | B13×24, B15×20, B14×17, B02×16, B04×12, B09×10 |
| B07 async（21） | B04×21, B08×14, B13×14, B02×13, B01×6, B14×5 |
| B21 C 互操作（26） | （源文件是 pyadamas 扩展语法，CPython ast 解析失败，其它 detector 记 n/a） |

含义：
- **单个网关桶修完只是把首错后移**。B02 是典型：107 例中 62 例还会有内建调用面首错、51 例容器面首错。B02 的 annotation 只在部分文件是唯一门。
- **B04/B03 是真正的入口**（每文件第一屏就是 import）；但它们背后紧跟 stdlib 调用面（B14 78、B12 73、B13 48 的共现），所以 B03+B04 必须与「模块函数返回类型 + rt 调用映射」一起做，才可能真正 accepted。
- `idiom_all`（跨桶影响面）给出的长期排序与首错排序不同：**B13 318 > B02 289 > B14 287 > B15 270 > B04 243 > B01 171 > B12 141**。首错排序适合定「先拆哪道门」，idiom_all 适合定「平台能力的最终价值」。

## 4. 路线图建议

### 4.1 首批 5 桶（lead 要求）

按「同能力域合批 + 依赖顺序」给出（括号内为单门乐观上界）：

1. **B04 import 模块**（179，XL）——最大单桶，stdout 第一屏；同一能力域含 **B03 from-import**（41，M），合计 220 首错。
2. **B03 from-import**（41，M）——与 B04 共用模块成员表，建议同批实现。
3. **B02 注解形态**（107，L）——第二大门；但必须先定义 unknown 类型策略（B02 的 Any/object/裸内建名都落到 unknown），否则只是把 fail-closed 点后移。
4. **B01 缺注解形参/返回**（49，XL）——与 B02 同一能力域（推断/unknown）：语料是推断风格，lower 是全注解驱动，这是结构性缺口。
5. **B15 容器类型面**（37，L）——类型面入口；与 B14（17，M）同属「类型/方法表 breadth」，idiom_all 270/287，是网关之后第二层墙的主体。

> 为什么不是 score 前 5（B02/B04/B03/B15/B17）：B17（print，18 例）掩蔽太强（13 撞 B15、12 撞 B14、8 撞 B13），建议排到类型面之后。

### 4.2 分阶段（每阶段以工具复测为验收）

| 阶段 | 内容 | 口径上界 | 验收方式 |
|---|---|---|---|
| P0 正确性 | 修 5 例 accepted-IR 不逐字节 + 2 例 asm 不逐字节（§6） | 不增加 accepted | `--tsv` 中 ir_ok/asm_ok 全 1 |
| P1 网关 | B03+B04（stdlib 模块表：成员声明、返回类型、rt 调用名；从 stdlib/sigs 与 stage0 实现生成） | 365 | 复跑工具看 accepted / IR 逐字节 |
| P2 推断/unknown | B02+B01（unknown 槽建模；可选把 selfhost/typecheck 的 infer_* 接入 canonical lower） | 568 | 同上；注意 IR 逐字节是硬判据，不能用猜类型刷 accepted |
| P3 类型面 | B15+B14+B13+B17+B12+B16+B18（逐表补容器/方法/内建/签名/迭代/运算符矩阵） | 737（名义） | 同上；此阶段开始 idiom_all 大的桶收益显现 |
| P4 深水区 | B05/B06/B07/B08/B09/B10/B20/B22/B23/B24 等（类布局、协程、生成器、闭包、语句形态） | 按需 | 单独立项，不建议与 P1-P3 并行 |
| 范围外 | B21 C 互操作（26）+ B26 语言扩展（3）+ stage0_skip（2） | — | 明确不计入纯 Python 生产化口径（分母 708） |

**预算提醒**：P1/P2 是 XL 级（模块表 + unknown 类型是平台能力），P3 是大量 M/L 级机械补表。建议 lead 用「每完成一个桶/能力域 → 用本工具 `--classify-only` 复测首错分布与 accepted」的方式迭代，而不是按上界表承诺数字。

## 5. 每桶最小 repro（自动验证 24/24）

`--repro` 会为每桶写一只自包含小例到 `build/r44-corpus-gaps/repro/`，跑 pa_compiler canonical，首错按同一套桶规则归类，须等于期望桶。当前 **24/24 全 OK**：

| 桶 | repro | 首错 |
|---|---|---|
| B01 | B01_unannotated_param.py | annotation（缺注解形参） |
| B02 | B02_object_annotation.py | annotation Name(object) |
| B03 | B03_from_import.py | from-import |
| B04 | B04_import_module.py | import os |
| B05 | B05_class_inheritance.py | class inheritance |
| B06 | B06_field_default.py | field default value |
| B07 | B07_async_function.py | async function |
| B08 | B08_yield_expr.py | expr bin Yield |
| B09 | B09_nested_function.py | nested function definition |
| B10 | B10_list_comprehension.py | expression kind LC |
| B11 | B11_fstring_conversion.py | f-string conversion |
| B12 | B12_default_param.py | default parameter value |
| B13 | B13_range_value.py | call to unknown function range |
| B14 | B14_str_rsplit.py | method call .rsplit |
| B15 | B15_dict_float_value.py | dict key/value type |
| B16 | B16_for_hetero_tuple.py | for iterable type tuple[int, str] |
| B17 | B17_print_list.py | print(list[int]) |
| B18 | B18_str_mul_int.py | binary op * on non-int |
| B20 | B20_implicit_field_none.py | implicit field A.n = None |
| B21 | B21_cimport.py | statement leaf CImport cstdio |
| B22 | B22_del_stmt.py / B22_slice_assign.py | statement Delete / expression kind LABELED |
| B23 | B23_finally_return.py | early exit through finally |
| B24 | B24_tuple_unpack_assign.py | assignment target |

这些 repro 可直接当后续轨的回归测试骨架（未提交 tests/；R43 splitall 已合并，仅作参考）。

## 6. 正确性风险（不是缺口，是 bug 面；建议优先）

| 类别 | 用例 |
|---|---|
| accepted 但 IR 不逐字节（5） | 187_str_smallint_divconst.py, 301_inline_exc_frames.py, 455_divconst_pow2.py, except_multi_no_parens.py, str_concat_module.py |
| IR 逐字节但 asm 不逐字节（2） | del_raise_paths.py, vect_int_eq_count.py |
| stage0_skip（2，不在口径内） | 340_exc_class_value.py, 341_io_stringio.py（stage0 自身 check 拒绝） |

工具只报 accepted 数；**生产化判据应是 accepted 且 IR+asm 逐字节**。当前后一口径只有 31/739，扩语料时必须保持 IR 逐字节，不能用放宽类型猜测把 accepted 刷上去。

## 7. 抽样验证（10 个桶代表用例，人工点检）

| # | 用例 | 首错 | 桶 | 机械核对 | 人工确认 |
|---|---|---|---|---|---|
| 1 | 11_closure.py | annotation（空） | B01 | hit (95, apply, fn) | ✓ 95 行 `def apply(fn, x: int)`，fn 缺注解 |
| 2 | 128_send_type.py | annotation Subscript | B02 | hit (3, sub, Generator[int, int, None]) | ✓ 返回注解 Generator[...] 非 list/dict/tuple |
| 3 | 141_stdlib_pathlib_extra.py | from-import | B03 | hit (1, pathlib, Path) | ✓ 第 1 行 `from pathlib import Path` |
| 4 | 100_linalg.py | import linalg | B04 | hit (2, linalg) | ✓ 第 2 行 `import linalg` |
| 5 | 130_throw_class.py | class inheritance | B05 | hit (6, MyError, Exception) | ✓ 第 6 行 `class MyError(Exception)` |
| 6 | 118_suspend_expr.py | async function | B07 | hit 81 | ✓ 第 81 行 `async def add(...)` |
| 7 | 174_gc_construct_roots.py | expr bin Yield | B08 | hit 21 | ✓ 第 21 行 `yield 1` |
| 8 | 231_float_dict.py | dict key/value type | B15 | hit (8, dict[str, float]) | ✓ 第 8 行 `d: dict[str, float] = {}` |
| 9 | 101_cimport_struct.py | unknown name cstdio | B21 | hit `cimport cstdio` | ✓ 第 2 行 `cimport cstdio` |
| 10 | 14_dict.py | for iterable type dict[str, int] | B16 | 弱启发 `for d` | ✓ 第 12 行 `for k in d:` |

结论：10/10 归因成立（首错构造确实存在且与桶语义一致）；其中 9 例强证据，1 例（B16）为弱启发+人工确认。另：初版规则曾把 8 个 cimport/ptr 扩展语法文件误归 B02（如 113_qsort.py），已加 refine（源文件含 cimport/ptr/struct → B21），B02 从 111 降到 107、B21 从 17 升到 26。

## 8. 工具局限与后续

- **首错口径**：只取第一条 stderr；同一文件后续墙不可见，`cum` 上界偏乐观。
- **effort 权重主观**：S/M/L/XL=1/2/4/8 是相对值；score=count/effort 仅用于排序，不是工时。
- **证据分两级**：construct 桶（B01-B05、B07、B09-B12、B21、B22、B24 等）机械核对率 99.2%（522/526），是强结论；heuristic 桶 B16/B17/B18 核对率仅 28%/44%/43%，只能说明文件里存在该类形态，具体首错元凶需 `--explain` 人工看。
- **B21/B26 文件**多为 pyadamas 扩展语法，CPython ast 解析失败，其它桶 detector 对它们记 n/a（共现矩阵为空）。
- **R43 splitall 兼容（已同步）**：拼接顺序唯一来源 = `tools/selfhost_manifest.py`（`--emit compiler`；canonical = parser+asm+lower+pc，当前 22 段）。工具不内置 R39 列表，splitall 再拆段/重排会自动跟随；旧树（R39-R42 无 manifest）才退回 LEGACY 兼容列表；`--pa-compiler` 可直接复用既有产物。同步复测（master `805113a3`）：accepted/IR/asm = 38/33/31、rejected 699、27 桶逐桶计数与拆段前一致，scan 1.38–1.42s 无退化。**本轮仍只改 tools/+docs/，未改 selfhost/*.py。**
- 后续可加：`--top` 只扫前 N 类、按桶导出 `--repro` 到 docs、把 idiom_all 与 cooccur 用于自动排序（当前人工判断）。

## 9. 交付物

| 文件 | 说明 |
|---|---|
| `tools/selfhost_corpus_gaps.py` | 只读分析工具：扫描/归桶/证据核对/最小 repro/报告（默认产物写 build/r44-corpus-gaps/） |
| `docs/r44-corpus-gaps.md` | 本文档：桶表、掩蔽分析、路线图、抽样验证、局限 |
| `build/r44-corpus-gaps/report.md` | 自动生成全量报告（含每桶 top10 代表用例、共现、风险、口径） |
| `build/r44-corpus-gaps/repro/repro.md` | 每桶最小 repro 与验证结果（24/24） |
