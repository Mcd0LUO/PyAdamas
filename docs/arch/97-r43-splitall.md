# R43 自举源全量拆分（splitall：selfhost/ 全部 .py <=1200 行）

> 日期：2026-12-11 ｜ 基线：master `72e5bb81` ｜ 分支：`p413-splitall` ｜ 唯一构建者：stage0（C++）
> 改动面：`selfhost/` 29 个拆分段文件（11 个超限文件切片）+ `tests/check_size.sh` 扫描范围扩展 +
> `tools/selfhost_manifest.py`（新增，拼接顺序单一事实来源）+ `tools/selfhost_split_check.py`（重写，全组校验）+
> 17 处 harness/工具同步 + `selfhost/README.md` / 本文。**零 C++ / runtime 改动、零语义改动。**

## 1. 动机

R39 已把 `asm.py`（5755 行）/ `lower.py`（6801 行）拆成 3-4 段，但 `selfhost/` 其余文件仍远超
`tests/check_size.sh` 的 1200 行硬限，且该脚本当时只扫 `src/*.cpp/*.h`。用户要求：**把 `selfhost/`
全部纳入 1200 行硬限（与 src/ 同规则）**。因此 R43 把 11 个超限文件机械切片，`selfhost/*.py`
（31 个文件 = 29 段 + `lexer.py` + `frontend.py`）全部 <=1200 行。

硬约束：

1. **每文件 <=1200 行**（含段头注释）；
2. **纯文本按原行序切分、零逻辑改动**：剥掉段头块后按序拼回 == 原文件逐字节；
3. 拼接顺序**显式文件列表、禁止 glob 排序**；所有 harness 共用同一份顺序定义；
4. canonical 335/335、stage1 6/6、stage2 fixed-point `P1==P2` 与 `stage2==stage3` 不得回归。

## 2. 拆分结构与顺序契约

切点全部落在 AST 顶层定义或类体方法边界（`def`/`class` 起始行，含装饰器行），原行序不变；
类体内切分的段头注释按类体缩进书写。每段文件头 5 行 `R43-SPLIT-HEADER` 块写明本段序号/原行区间
与**顺序契约**（`tools/selfhost_split_check.py` 校验时整块删除）。

| 组 | 段数 | 顺序（行数） |
|---|---|---|
| 语法 | 3 | `parser.py`(1143) -> `parser_parse.py`(1174) -> `parser_atom.py`(667) |
| 脱糖 | 2 | `desugar.py`(670) -> `desugar_class.py`(1133) |
| 类型检查 | 5 | `typecheck.py`(1075) -> `tc_decl.py`(1176) -> `tc_stmt.py`(1173) -> `tc_expr.py`(975) -> `tc_main.py`(812) |
| asm（IR->asm） | 8 | `asm_parse_meta.py`(795) -> `asm_parse.py`(787) -> `asm_sort.py`(232) -> `asm_analysis.py`(1011) -> `asm_emit_alu.py`(1126) -> `asm_emit.py`(733) -> `asm_func.py`(709) -> `asm.py`(751) |
| lower（AST->IR） | 8 | `lower_base.py`(898) -> `lower_ir.py`(868) -> `lower_import.py`(970) -> `lower_expr.py`(975) -> `lower_op.py`(863) -> `lower_call.py`(937) -> `lower_stmt.py`(1056) -> `lower_mod.py`(1061) |
| 驱动 | 3 | `pc_base.py`(377) -> `pc_native.py`(1077) -> `pa_compiler.py`(1153) |

**canonical 全链顺序契约**（`tools/selfhost_manifest.py --emit compiler`）：

```
parser 3 段（裁掉 parser_atom.py 的 def main 尾）
-> asm 8 段（裁掉 asm.py 的 def main 尾）
-> lower 8 段 -> pc 3 段（pa_compiler.py 含 main）
```

- IR 模式 = `--emit asm_ir`（asm 8 段，含 `asm.py` 的 main）；
- L4/L5 前端层用 manifest 的 `typecheck`/`parser`/`desugar` 组按序拼接（splice 内多段模块）；
- `--emit-modules DIR` 生成「整模块文件」（`selfhost_check_diff.sh` / `selfhost_ast_diff.sh` /
  `bootstrap_fixedpoint.sh` 逐模块探针用；module-build 的 `from parser import` 语义与拆分前一致）。

## 3. 同步更新的入口（全部经 tools/selfhost_manifest.py）

| 入口 | 改动 |
|---|---|
| `tools/selfhost_manifest.py`（新增） | 7 组显式文件列表 + `--emit compiler/asm_ir` + `--emit-modules` + `--group` |
| `tools/selfhost_splice.py` | `MODULES.parser/desugar/typecheck` 改多段列表；`compiler` 列表由 manifest 生成；`module_source` 支持类体内切分段（文本级裁 main）；`MODULE_BY_FILE` 支持多段 import 解析 |
| `tools/selfhost_split_check.py` | 重写：6 组全量校验（顺序契约/行限/剥头拼回逐字节/顶层名序列）；asm/lower 基线 = `72e5bb81` 既有拆分段拼接，其余组基线 = `72e5bb81` 整文件 |
| `tools/selfhost_asm_diff.sh` | canonical/IR 拼接改 manifest emit |
| `tools/selfhost_e2e.sh` / `selfhost_io_e2e.sh` / `selfhost_l5_accept.sh` | 拼接改 manifest emit |
| `tools/bootstrap_fixedpoint.sh` | [1] 拼接改 manifest emit；逐模块探针改用 `--emit-modules`（pa_compiler 仍 fail-closed 探针） |
| `tools/bootstrap_fixedpoint2.sh` | amalgam 改 manifest emit（`--extra-src` 契约保留）；amalgam.tsv 行来源改 manifest 文件列表 |
| `tools/selfhost_stage1_probe.py` / `selfhost_corpus_report.py` | 构建源改 manifest；探针 module-build 改 `--emit-modules` |
| `tools/selfhost_check_diff.sh` | 在 `$WORK/modules` 生成整模块后 `cd` 进去 build typecheck.py |
| `tools/selfhost_ast_diff.sh` | 同上，frontend/parser 入口在模块目录 build |
| `tools/selfhost_l4_gaps.py` / `selfhost_l5_gaps.py` | 静态普查改用「拼回原文件」（`--emit-plain` 同源逻辑），行号保持原文件口径 |
| `tools/checkall.sh` | T4 映射补 `parser*`/`desugar*`/`tc_*`/`asm*`/`lower*`/`pc_*`；`selfhost_manifest.py` 归 T4-ALL |
| `tests/check_size.sh` | 文件行数硬限扫描加入 `selfhost/*.py`（ALLOW_FILES 仍为空） |
| `selfhost/README.md` / `docs/index.md` / 本文 | 结构、顺序契约、行数表 |

## 4. 等价性证明（逆变换逐字节 + 顶层名字 + 行限）

复现：`python3 tools/selfhost_split_check.py`（退出码 0 = 全部等价）。6 组结果（2026-12-11 实跑）：

| 组 | 段数 | 拼回行数 | 重建 sha256[:16] | 基线 sha256[:16] | 顶层名字数 |
|---|---|---|---|---|---|
| parser | 3 | 2969 | `3c3eea31cae69ea0` | `3c3eea31cae69ea0` | 29 |
| desugar | 2 | 1793 | `06cf0aa99423e6fc` | `06cf0aa99423e6fc` | 72 |
| typecheck | 5 | 5186 | `64b98cde6a8cb2a0` | `64b98cde6a8cb2a0` | 60 |
| asm | 8 | 6104 | `b915d99f922498c8` | `b915d99f922498c8` | 235 |
| lower | 8 | 7588 | `f2719dcb6ae91363` | `f2719dcb6ae91363` | 298 |
| pa_compiler | 3 | 2592 | `1ca24d2dd9f4bcce` | `1ca24d2dd9f4bcce` | 29 |

> asm/lower 的基线 = `72e5bb81` 的既有 R39 拆分段按序拼接（剥 R39 头块；R39 已证明其 ==
> `6747e514` 原单文件 + 记录在案的 i2s 修复）。其余组基线 = `72e5bb81` 的整文件。

自举源总行数 26232 -> 26377（+29 段 x 5 行段头注释），**除段头外逐字节相同**。

## 5. 验收（2026-12-11，stage0 = 主仓库 `build/lead/pyadamas` 0.952；全部实跑）

| # | 口径 | 结果 |
|---|---|---|
| 1 | `selfhost_asm_diff.sh --canonical` | **PASS 335/335**，`ir_ok=335`、`runtime_ok=335`、fail=0、`total_asm_lines=359790` |
| 2 | stage1 harness（`selfhost_splice.py stage1 --l5-check-diff --require-stage1-full`） | **accepted 6/6**（L0-L5）；基线 `baseline_ok=true`；stage1 钩子 6/6 `ok`；用时 140.8s |
| 3 | L5 全口径（同上） | tokens **739/739**、ast **734/734**、check **739/739**、IR **335/335**、asm **335/335**、check_diff **872/872**（fp=0 fn=0）；`all_ok=true` |
| 4 | `selfhost_e2e.sh` | **36/36**、fail=0；负例 **25/25** |
| 5 | `selfhost_io_e2e.sh` | e2e **10/10**、auto **10/10**、canonical **10/10**、stage0 **10/10**；负例 **3/3** |
| 6 | `selfhost_ast_diff.sh --entry frontend` | **734/734**（100%，mismatch/desugar-gap/typecheck-gap/parse-error 全 0） |
| 7 | `selfhost_check_diff.sh` | **872/872**（rate 100%；positive 755/755、negative 117/117、首错行号 117/117、fp=0 fn=0） |
| 8 | `bootstrap_fixedpoint2.sh --amalgam <L5>` | **RESULT: OK**：`P1==P2=1`（**2,006,187 行 asm 逐字节相同**，sha256 `7c227b12d4ec3df2…`）、`stage2==stage3=1`（二进制 10,731,176B sha256 `bd1dd753bd66050a…` 相同）；verdict `fixed_point=1 binaries_equal=true corpus_diff=0` |
| 9 | `tests/check_size.sh` | 通过（selfhost/*.py 全部 <=1200 行；扫描范围已加 selfhost） |
| 10 | `tools/check_docs_links.py` / `check_doc_numbers.py` | 通过（532 个相对链接 0 失效） |
| 11 | `python3 tools/selfhost_split_check.py` | 6 组 `EQUAL(逐字节)`（顺序契约齐全、每段 <=1200、顶层名序列一致） |

拆分前后对照：canonical 335/335（pass/ir/run 三项）与 `total_asm_lines=359790` 和拆分前一致；
stage2 fixed-point 的 **asm 行数 2,006,187 与 R42 基线相同**。注意：段头注释使被自编译源码的
**源行号整体偏移**，因此 P1==P2 的 asm sha（`7c227b12…` vs R42 `088b38ec…`）与 stage2 二进制
（10,731,176B vs R42 10,731,152B）与 R42 基线**不同**——fixed-point 性质（P1==P2、stage2==stage3、
corpus_diff=0）不变，但跨轮产物不可逐字节比较。

## 6. 未验证 / 风险 / 负结论

1. 拆分段不是独立可编译单元（类体内切分尤其如此）；新增 harness 必须走 manifest 的组拼接或
   `--emit-modules`，**不能直接 build 单段文件**。
2. `bootstrap_fixedpoint.sh` 的逐模块探针语义保持：lexer/parser/desugar/frontend/typecheck 走整模块
   （`--emit-modules`），`pa_compiler` 仍为独立段 fail-closed 探针（与拆分前同为 rejected）。
3. 本分支未改 C++/runtime，未跑 difftest / ASan（AGENTS.md §3/§4：非必要不跑）。
4. 文档里的历史 R30/R29 段落标记为存档（数字已过时）；当前结构以本文与 selfhost/README.md 第 0 节为准。
5. **跨轮产物不可比**：段头注释改变自举源行号 -> 自编译产物的行号注解整体偏移；P1==P2 行数仍为
   2,006,187，但 asm sha / stage2 二进制大小与 R42 不同（R42：`088b38ec…` / 10,731,152B；
   R43：`7c227b12…` / 10,731,176B）。判定口径仍是 harness 内部的 P1==P2 + stage2==stage3。
6. `bootstrap_fixedpoint2.sh` 的**默认拼接路径**（不带 `--amalgam`）未整跑（验收用 `--amalgam <L5>`）；
   只单独验证了 manifest `--emit compiler --extra-src` 与 shell 参数展开。
7. `selfhost_stage1_probe.py` / `selfhost_l5_gaps.py` 只做了语法与数据路径更新，未整跑（两者非闸门）。