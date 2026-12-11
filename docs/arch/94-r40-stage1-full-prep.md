# 94 — R40 stage1-full 预研：L5（整个自举编译器）拼接 + 基线 100% + 缺口清单（2026-12-11）

> 主题：把 stage1 拼接从前端 L0–L4 扩到 **L5 = 整个自举编译器**（lexer/parser/desugar/typecheck
> + R39 拆分的 lower 三段 + asm 四段 + pa_compiler 驱动），产出可复现基线（stage0 编 L5 →
> 与 stage0 原生工具逐字节 100%）与「L5 距离被 pa 编译器接受还差 X 项」精确清单。
> 工具：`tools/selfhost_splice.py`（新增 L5 层/多模 driver/L5 canonical 基线）+ 新
> `tools/selfhost_l5_gaps.py`（缺口清单）；入口 `tools/selfhost_stage1_frontend.sh`。

## 0. 结论（先看这个）

| 项 | 结果 |
|---|---|
| L5 拼接件 | **26751 行**（sha 166cb15a9994e3d2；顶层名 714；compiler 段内部保留重名 6 组） |
| stage0 编 L5（基线） | rc=0，**6015 ms** |
| L5 tokens / ast / check（tests/run） | **739/739、734/734、739/739**（逐字节） |
| **L5 canonical 全链**（tests/selfhost/asm_cases） | **316/316 accepted，IR 316/316 + asm 316/316 逐字节**（baseline_ok=True） |
| pa_compiler canonical 对 **L5** | 拒绝，首错 **`unsupported: class decorator`**（2714 ms） |
| pa_compiler canonical 对 **编译器拼接源自身**（stage2 预演） | 拒绝，同一首错 `unsupported: class decorator` |
| 「L5 被接受还差 X 项」 | **基线 06206c44 上 8 项（7 类）**：类装饰器/@dataclass、from-import、隐式字段（局部名/一元）、import time、str.split、下标 AugAssign、重名顶层 def；**合并 R40 l4split（L4 接受 + canonical 318）后降为 7 项（6 类）**——str.split 由 L4 修复移除，见 §6 |

**关键发现（修正 R39 预判）**：L5 首错**不是** L4 的 `str.split`，而是 `@dataclass` 类装饰器。
pa 编译器 lowering 对「类/模块级声明」的预扫描（class decorator → 隐式字段 → import）发生在
函数体 typecheck/lower 之前，因此 asm_parse.py 的 2 个 `@dataclass` 先命中；`str.split` 是
链路第 6 环。**L4 修好 `str.split` 后 L5 仍需另外 6 类支持才能被接受。**

## 1. 实现（只加 harness，不改 selfhost/*.py）

### 1.1 L5 层（`tools/selfhost_splice.py`）

| 拼合单元 | 源文件 | 行数 | L5 内改名/编辑 | 入口处理 |
|---|---|---|---|---|
| lexer | lexer.py | 991 | 3 / 7（utf8_char_tok、read_source_tok、TokLexer） | 裁入口尾 |
| parser | parser.py | 2958 | 1 / 1（run_main_psr） | 裁入口尾 |
| desugar | desugar.py | 1794 | 2 / 22（name_of_dsg、has_group_dsg） | 无尾 |
| typecheck | typecheck.py | 5172 | 2 / 129（ann_ty_chk、q_chk） | 裁入口尾 |
| **compiler** | asm_parse/asm_analysis/asm_emit/asm + lower_base/expr/stmt + pa_compiler | **15756** | 0 / 0（单拼合单元） | asm.py/pa_compiler.py 各自裁 main |
| driver（新增，85 行） | tools 生成 | — | — | 多模入口 main |

- **compiler 段必须作为单一拼合单元**：段间靠裸名互引（pa 无 import）、段内有同名 def
  （后定义覆盖），与既有 `tools/selfhost_e2e.sh` 的构建源**同序同文**才能保证语义等价。
  为此新增 `bare_deps={"compiler": ["parser"]}` 断言：编译器段裸引 parser 的顶层名
  （Lexer/Node/parse_source/read_source…）不得被改名，否则静默断链（实测 0 冲突）。
- L5 顶层重名：前端 4 组（Lexer/read_source/utf8_char/run_main）+ 跨段 4 组（name_of/has_group/
  ann_ty/q）由改名器解决（AST+token 双校验通过）；compiler 段内部 6 组（u_utf8/unsup/head_args/
  grp/maybe_grp/EXC_TYPE_NAMES）**声明式保留**（`allow_dup_tops`，manifest 记录 dup_tops）。
- driver 兼作探针：`tokens/ast/check`（复用 L0–L4 口径，跑 tests/run 全语料）+ `ir`/`canonical`/
  `native`（直接走编译器主体；canonical 产物 = `<out>.s` + `<out>.s.ir`），未命中时回退 pa_compiler CLI。

### 1.2 L5 基线（stage1 第 3c 节）

stage0 编 L5 拼合件 → 跑 canonical 全链；`-O0` 简化开关契约与 `tools/selfhost_asm_diff.sh` 完全一致
（PYADAMAS_NO_RA=1/FWD_*=0/CALL_LEA=0/…/STR_INT_INLINE=1/I2S_RANGE=0）。**IR/asm 用字节读比较**
（stage0 Constant::quote 不转义裸 CR；str_cr_literal 一例曾因文本模式 universal newline 误报，已修）。
新增开关：`--no-l5`（跳过）、`--l5-check-diff`（额外跑 L5 check 扩展语料差分）、
`--require-stage1-full`（L5 被接受才算过）；`--require-stage1` 语义不变（L4 目标）。

## 2. 缺口清单（每项最小 repro + 期望 IR 形态，实测）

推进链（对**编译器拼接源**逐轮中和首错后的真实首错序列，仅用于排序测量）：

    class decorator → implicit field(UMap.buckets=局部名) → implicit field(UMap.before=一元 -)
    → implicit field(UMap.next_resize=局部名) → import time → method call .split
    → non-name augassign target(下标 38 处) → function index order mismatch: u_utf8(重名 def)

| # | 缺口 | 源码命中（编译器段） | 最小 repro | 首错 | 期望 IR（stage0 ir -O0 实录片段） |
|---|---|---|---|---|---|
| 1 | 类装饰器 `@dataclass` | asm_parse.py:60,176（2 处） | `class_decorator_dataclass` | `unsupported: class decorator` | `class c0 P (2 fields, vtable f1 f2 f3)` |
| 2 | `from-import`（dataclasses） | asm_parse.py:21 | `from_import_dataclasses` | `unsupported: from-import` | `call.rt pa_sys_exit(%14)` 等 |
| 3 | 隐式字段由**局部名**赋值 | lower_base.py UMap.buckets:347 / next_resize:386 等 6 处 | `implicit_field_from_local` | `implicit field A.x initializer name q (非形参/局部推断未建模)` | `class c0 A (1 fields…)` |
| 4 | 隐式字段由**一元表达式**赋值 | lower_base.py UMap.before:348（链中和 5 处赋值） | `implicit_field_unary` | `implicit field B.v initializer kind BIN UnaryOp(-)` | `class c0 B (1 fields…)` |
| 5 | `import time` + `time.perf_counter` | pa_compiler.py:33 / 2457 等 8 处 | `import_time_perf` | `unsupported: import time` | `func f0 __pa_main()` + `call.rt pa_sys_exit` |
| 6 | `str.split`（与 L4 同一缺口） | asm_parse.py:724,1150,1247 + pa_compiler.py:2238,2247（5 处；L4 typecheck 另有 7 处） | `str_split` | `unsupported: method call .split` | `call.rt pa_sys_exit` + `const.none` |
| 7 | **下标目标** AugAssign | asm_analysis.py:313/322/623、asm_emit.py:348、asm.py:498/634、lower_base.py:213 等 41 处（链中和 38） | `augassign_subscript` | `unsupported: non-name augassign target` | `func f0 __pa_main()` + `call.rt pa_sys_exit` |
| 8 | 重名顶层 def（后定义覆盖） | u_utf8(asm.py/lower_base.py)、unsup/head_args/grp/maybe_grp(lower_base/pa_compiler) 5 组 + 重名全局 EXC_TYPE_NAMES 1 组 | `duplicate_top_def` | `unsupported: function index order mismatch: f` | `func.addr f1/f2/f3` 三条 |

**对照（实测已接受，不构成缺口）**：属性目标 AugAssign（`self.n += 1`）、条件表达式（编译器段 20 处）、
`list[list[int]]` 嵌套容器注解。**负结论**：不能把「L4 修完 str.split」当作 L5 就绪；
@dataclass/from-import 与隐式字段推断是两块独立的前置（前者可用「asm_parse 手写 __init__ 去 dataclass」
或 pc 建模 @dataclass 二选一；后者建议给 pc 的 implicit-field 推断补「局部名 → 按局部静态类型」与「一元常量」）。

## 3. 复现

```bash
# 1) L5 拼接 + stage0 基线 100%（约 72s；含 L0–L4 原口径）
PYADAMAS_STAGE0=/src/luo-proj/pyadamas/build/lead/pyadamas \
  bash tools/selfhost_stage1_frontend.sh --work /tmp/s1 --json /tmp/s1.json
#    3c 节应打印：cases=316 ref_ok=316 accepted=316 ir=316 asm=316；baseline_ok=True
# 2) L5 缺口清单（约 37s：两处 canonical 尝试 + 8 轮推进链 + 11 只最小 repro）
PYADAMAS_STAGE0=/src/luo-proj/pyadamas/build/lead/pyadamas \
  python3 tools/selfhost_l5_gaps.py --work /tmp/l5gaps --json /tmp/l5gaps.json
# 3) 只看拼合（不调用 stage0）
python3 tools/selfhost_splice.py gen --work /tmp/gen   # L5_full 26751 行 / dup_tops 6 组声明式保留
```

## 4. 实测环境与口径

- stage0：`/src/luo-proj/pyadamas/build/lead/pyadamas`（0.952，R39 master 06206c44）；分支 p410-l5prep。
- 全量 stage1（L0–L5）：**71937 ms**（jobs=8；6 层构建 L0–L5：230/751/1322/1475/2613/6015 ms；
  L4 check 扩展差分 872/872；L5 canonical 316 例。日志 /tmp/s1full2.log）。
- L5 缺口工具：**37067 ms**（其中推进链 8 轮）。
- canonical 对照口径 = `tools/selfhost_asm_diff.sh --canonical`（固定 -O0 简化开关；IR 对 stage0 `ir -O0`，
  asm 对 stage0 `asm -O0`，逐字节）。
- 未验证：本次未构建 C++ 编译器（不碰 build/lead）；未跑 checkall（改动面 = tools/ + docs/，按 AGENTS T0 由 lead 闸门）；
  L5 被接受后的 stage1 钩子（emit→cc→对拍）尚未在真实 L5 上触发（当前 0/2 不可达）。

## 5. 下一步（R40 建议顺序）

1. **@dataclass + from-import**（缺口 1/2）：最低成本是改 selfhost 源（asm_parse 手写 `__init__`，保留 2 个占位类），或给 pa 编译器补 class decorator/dataclass 展开 + from-import（stdlib 签名）。
2. **隐式字段推断补洞**（缺口 3/4）：pc 的 implicit-field 支持「局部名（按局部推断类型）」与一元常量。
3. **`import time`**（缺口 5）：stdlib/sigs 的 time 已存在，补 pc 的模块内建表或把 stats 计时改为可选（自举源去 time）。
4. **`str.split`**（缺口 6，与 L4 同修）：`pa_str_method SPLIT` + list[str] 返回 + rc_temp。
5. **下标 AugAssign**（缺口 7）与**重名 def**（缺口 8：pc 接受后定义覆盖，或拆分源去重）→ L5 被接受。
6. 之后才是 stage2 fixed-point（同一 L5 源 → pc 产物 → 再编译自身逐字节）。

## 6. 合并 R40 l4split 后预演（分支 p410-l4split，实测）

并行轨 `p410-l4split`（L4 接受、canonical 316→318、修 `str.split`/`str(异常值)`）与本分支在临时
worktree 合并后复跑同一口径：

| 项 | 合并前（06206c44） | 合并 l4split 后 |
|---|---|---|
| L5 拼接件 | 26751 行（sha 166cb15a9994e3d2） | **26784 行（sha 1f4d3bba09622676）** |
| stage0 编 L5 | 6015 ms | **5747 ms** |
| L5 canonical（asm_cases） | 316/316（IR 316 + asm 316） | **318/318（IR 318 + asm 318 逐字节，baseline_ok=True）** |
| L4 canonical | 未接受（首错 str.split） | **接受** |
| L5 canonical 首错 | class decorator | **class decorator**（不变：类预扫描先于方法体） |
| 缺口推进链 | 8 轮（含 .split） | **7 轮（.split 消失）**：class decorator → 隐式字段×3 → import time → 下标 AugAssign → 重名 def |
| 缺口项 | 8 项（7 类） | **7 项（6 类）** |

> 合并口径：`git merge p410-l4split` + `git merge p410-l5prep`（docs/index.md 一处 expected 冲突，
> 保留双方条目即可）。这说明 **L4 的 str.split 修复不会让 L5 前进**：L5 首错自始至终是
> @dataclass 类装饰器，下一阶段必须按 §5 的顺序处理 6 类缺口。