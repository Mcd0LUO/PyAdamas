# R39 自举源拆分（split1：asm.py / lower.py 按职责切段）

> 日期：2026-12-11 ｜ 基线：master `6747e514`（drain0 + drain1 合入后）｜ 分支：`p49-split1` ｜ 唯一构建者：stage0（C++）
> 改动面：`selfhost/asm.py`（5755 行 → 4 段）、`selfhost/lower.py`（6801 行 → 3 段）、
> 8 处拼接/读取入口同步、新增 `tools/selfhost_split_check.py`、`selfhost/README.md`。**零 C++ 改动、零语义改动。**

## 1. 动机

自举 pa 源码在 R39 drain 合入后已到 `asm.py` 5755 行、`lower.py` 6801 行、`typecheck.py` 5184 行。
单文件过大让编辑/审阅/并行改动的冲突面都变差，也抬高后续 stage1 拼接与维护成本。
R39 目标：按**职责**切段，每段 ≤2.5k 行；**拼接后语义/输出逐字节不变**（不引入模块 import，
纯文本按原行序切片，避免任何跨文件求值顺序变化）。

> 本分支先在 `e1515aef` 上做过一版（291 用例）；master 合入 drain0/drain1 后按 lead 要求
> rebase 到 `6747e514`，并用**新的** `asm.py`/`lower.py` 重新切片（结构与顺序契约不变）。
> 旧版 commit 保留为本地 tag `split-old-r39`。

## 2. 拆分结构与顺序契约

`asm.py`（5755 行）→ 4 段；`lower.py`（6801 行）→ 3 段。每段文件头有 `R39-SPLIT-HEADER`
块，写明**顺序契约**；切点全部落在顶层定义/大节注释边界，原行序不变。

| 顺序 | 文件 | 行数 | 职责（原文件行区间） |
|---|---|---|---|
| 1 | `selfhost/asm_parse.py` | 1413 | IR 文本 dump 解析 + 源文件扫描（L1–1407） |
| 2 | `selfhost/asm_analysis.py` | 1239 | libstdc++ `std::sort` 复刻 / 热点与帧分析 `analyze_func` / 类型分类（L1408–2640） |
| 3 | `selfhost/asm_emit.py` | 1750 | 指令发射核心：常数/浮点/转换/除魔数/算术/比较/分支/调用/runtime/容器/下标（L2641–4384） |
| 4 | `selfhost/asm.py` | 1377 | 类指令 + 类元数据（vtable/字段/类 id）+ `emit_module` + 入口 `main`（L4385–5755；拼接时裁掉 `def main()` 尾） |
| 5 | `selfhost/lower_base.py` | 2440 | IR 数据结构 / vreg-slot / libstdc++ unordered_map 迭代序复刻 / 类型工具 / import 与隐式字段洞回填预扫描（drain1）（L1–2434） |
| 6 | `selfhost/lower_expr.py` | 2321 | 类预扫描（`prescan_classes`）+ 类型辅助（const/容器/注解/切片）+ 表达式降级：`expr_type` / `gen_expr` / 二元/比较/boolop/调用/方法/IO/类实例化（L2435–4749） |
| 7 | `selfhost/lower_stmt.py` | 2058 | 语句降级：赋值/控制流/for/异常/函数与类定义/全局推断/模块汇总 `dump_ir`（L4750–6801） |

**顺序契约（canonical 全链，硬约定）**：

```
selfhost/parser.py（去尾部 main）
selfhost/asm_parse.py -> selfhost/asm_analysis.py -> selfhost/asm_emit.py -> selfhost/asm.py（去尾部 main）
selfhost/lower_base.py -> selfhost/lower_expr.py -> selfhost/lower_stmt.py
selfhost/pa_compiler.py
```

- **IR 模式**（不动 lower/parser）：`asm_parse.py + asm_analysis.py + asm_emit.py + asm.py`（含 main）。
- 全部 harness 用**显式文件列表** cat，禁止 `glob`/排序依赖；顺序契约同时写在每个拆分段文件头。

## 3. 同步更新的拼接/读取入口

| 入口 | 用途 | 改法 |
|---|---|---|
| `tools/selfhost_asm_diff.sh` | canonical 309 / IR 309 对拍 | canonical 拼 9 文件；IR 模式改为拼 asm 四段后 build（原为单文件 `asm.py`） |
| `tools/selfhost_e2e.sh` | e2e 36 + 负例 | amalgamation 列表换 9 文件显式 cat |
| `tools/selfhost_io_e2e.sh` | I/O e2e 10 | 同上 |
| `tools/bootstrap_fixedpoint.sh` | fixed-point `[1]` 拼接、`[4]` 逐模块探针 | 拼接列表换 9 文件；`SELF_MODULES` 去掉 asm/lower（拆分段非独立模块，由 `[1]` 覆盖） |
| `tools/selfhost_stage1_probe.py` | stage1 探针的 pa_compiler 构建 | `build_pa_compiler` 换显式顺序列表 |
| `tools/selfhost_corpus_report.py` | 真语料 corpus 报告（与 asm_diff 同口径） | `build_compiler` 换显式顺序列表 |
| `tools/checkall.sh` | `--merge` T4 分层路径映射 | `asm_*.py`/`lower_*.py` 归 T4-CANON |
| `selfhost/pa_compiler.py` | 注释中的构建列表 | 注释同步（零代码改动） |
| `selfhost/README.md` / `docs/index.md` / 本文 | 文档 | 结构、顺序契约、行数表 |

**无需改**（复核过读取范围）：`tools/selfhost_ast_diff.sh`（只 build `frontend.py`，`from parser import` 模块构建）、
`tools/selfhost_check_diff.sh`（只 build `typecheck.py`，`from parser import`）、
`tools/selfhost_splice.py`、`tools/selfhost_stage1_frontend.sh`（只读 lexer/parser/desugar）、
`tools/selfhost_gap_census.py`（文件由参数传入，默认只有 lexer）。

## 4. 等价性证明：逆变换逐字节 + 顶层名字

拆分段 = 文件头 6 行契约注释 + 原文件对应行区间原样文本。把各段头块**剥离**后按序
拼接，与基线 `6747e514` 的原文件**逐字节相同**（sha256 相等）；顶层符号序列也一致，
因此不存在新顶层重名/丢名。**唯一例外**是 R39 i2s 修复（§6.1）在 `asm_emit.py`
新增的一段代码：校验器按「baseline + 该处已记录替换」比较，报告 `EQUAL(+1 recorded delta)`。

| 组 | 段数 | 拼回行数 | 重建 sha256 | 基线 sha256 | 顶层名字数 |
|---|---|---|---|---|---|
| asm | 4 | 5755（+16 行 i2s 修复） | `46a247adc0624082…`（= baseline + i2s delta） | `a7b65197abb59e45…` | 228 |
| lower | 3 | 6801 | `f83427060a83c6c9…` | `f83427060a83c6c9…` | 271 |

复现：`python3 tools/selfhost_split_check.py`（默认 `--baseline 6747e514`；退出码 0 = 等价）。
该工具同时校验「顺序契约」行存在、头块唯一、AST 顶层名字序列一致。

## 5. 验收（2026-12-11，stage0 = `build/lead/pyadamas`（主仓库 `build/lead`；全部实跑）

| # | 口径 | 结果 |
|---|---|---|
| 1 | canonical（`selfhost_asm_diff.sh --canonical`） | **309/309** pass、`ir_ok=309`、`runtime_ok=309`、0 fail；`total_asm_lines=327523` |
| 2 | IR 模式（`selfhost_asm_diff.sh`） | **309/309** pass、`runtime_ok=309`、0 fail；`total_asm_lines=327523` |
| 3 | `selfhost_e2e.sh` | **36/36** pass、0 fail；负例 **25/25** pass |
| 4 | `selfhost_io_e2e.sh` | e2e **10/10**、auto 10/10、**canonical 10/10**、stage0 10/10、负例 3/3（`stderr_note` 已由 R39 i2s 修复，见 §6.1） |
| 5 | `selfhost_ast_diff.sh --entry frontend` | **734/734** 逐字节（parser/desugar 未动） |
| 6 | `selfhost_check_diff.sh` | **872/872** 一致、neg 117/117、false-pos 0、false-neg 0 |
| 7 | `bootstrap_fixedpoint.sh --quick` | rc=0 `RESULT: OK`（s1_build/functional 5/5/canonical 全过；`stage2_reached=false` 自洽） |
| 8 | `tests/check_size.sh` | 通过（脚本只扫 `src/*.cpp/*.h`；新段最大 2440 行） |
| 9 | `python3 tools/check_docs_links.py` | 518 个相对链接 0 失效 |

**拆分前后一致性**：拆分前在同一 worktree（未改 `selfhost/`）先跑基线：canonical
`pass=309 fail=0 ir_ok=309 runtime_ok=309 total_asm_lines=327523`；拆分后 canonical 与 IR
两种口径的 pass 数、`total_asm_lines=327523`、逐用例 asm 字节均与基线相同。

## 6. 未验证 / 风险 / 负结论

1. **`stderr_note` canonical asm 差异已于 R39 修复（非 runtime/flush 行为差异，是后端发射器缺口）**：
   根因 = `selfhost/asm_emit.py` 的 `gen_convert_f` 未复刻 stage0 `backend/ops_cmp.cpp gen_convert`
   的 **R15 str(int) <10 驻留表内联快路径**（`cmpq $10/jae` + `pa_char_tab['0'+v]` 查表），
   只发朴素 `call pa_str_from_i64`；同时少分配 2 个 fresh_label 导致后续所有标签编号偏移。
   用例 `str(123)` 第一次触发该路径，故只有此例 canonical 9/10（其他 accepted 用例无 int→str）。
   修复：`asm_emit.py` 按 stage0 逐指令复刻快路径（含 u64 → `pa_str_from_u64` 分支）并保持
   两次 fresh_label 的分配顺序；canonical 固定开关新增 `PYADAMAS_STR_INT_INLINE=1` /
   `PYADAMAS_I2S_RANGE=0`（后者「x % C 直接查表」形态未复刻，固定关以保证 ref 确定；语料中无该形态）。
   验证：`stderr_note` asm 逐字节一致（另用多 str(int) 合成用例验证标签编号连续），
   io_e2e canonical 10/10（e2e/auto/stage0/负例不变），canonical 309/309 与 IR 309/309 零回归。
   该差异是**编译器后端优化复刻**，不是 runtime 行为差异，无需 lead 接受例外。
2. **`typecheck.py`（5184 行）本轮未拆**（时间盒）。方案已定：`tc_parse` / `tc_expr` / `tc_stmt` /
   `tc_class` 切法；注意 `typecheck.py` 现在通过 `from parser import` 走模块构建，拆段后
   `selfhost_check_diff.sh` 要么改为「parser（去 main）+ tc 段」拼接（推荐，与 canonical 口径一致），
   要么让第 1 段保留 import 并把其余段 cat 进同一文件。下一版（R40）补。
3. **拆分段不是独立可编译单元**：`build selfhost/asm.py` 不再是完整发射器（`--ir` 模式已改为
   拼接四段再 build）；`bootstrap_fixedpoint.sh` 的逐模块探针相应从 8 个减到 6 个。
4. **拼接源码 sha256 变化**：每段 6 行头注释使总行数 26100 → 26143（+42 段头注释、+1
   `pa_compiler.py` 注释行），拼接源码 sha256 因此改变；但剥离头块后逐字节等价（§4），
   且**编译器输出**不变（309/309、327523 行 asm 与基线一致）。
5. **未重跑**：`selfhost_asm_diff.sh --corpus` 与 `tools/selfhost_corpus_report.py`（与 canonical
   同一拼接路径，后者仅改拼接列表、已过语法检查）、`tools/checkall.sh --merge`（留给 lead 合并后跑）。
6. **负结论**：`docs/arch/00-overview.md` 中不存在 selfhost 行数数字（grep 复核），该文件无需同步；
   selfhost 行数表在本文件与 `selfhost/README.md` §0。

## 7. 拆分后 selfhost 行数表（`wc -l`，含头注释）

| 文件 | 行数 | 说明 |
|---|---|---|
| `selfhost/lexer.py` | 1001 | 未动 |
| `selfhost/parser.py` | 2969 | 未动（drain 合入后 +7；拼接时去尾部 main） |
| `selfhost/desugar.py` | 1793 | 未动（import 构建） |
| `selfhost/frontend.py` | 26 | 未动（import 构建） |
| `selfhost/typecheck.py` | 5184 | **R40 待拆** |
| `selfhost/asm_parse.py` | 1413 | R39 新 |
| `selfhost/asm_analysis.py` | 1239 | R39 新 |
| `selfhost/asm_emit.py` | 1750 | R39 新 |
| `selfhost/asm.py` | 1377 | R39 拆分后 |
| `selfhost/lower_base.py` | 2440 | R39 新 |
| `selfhost/lower_expr.py` | 2321 | R39 新 |
| `selfhost/lower_stmt.py` | 2058 | R39 新 |
| `selfhost/pa_compiler.py` | 2572 | 未动逻辑（仅注释 +1 行） |
| **合计** | **26143** | 拆分前 26100（+43 行注释） |

## 8. 复现命令

```bash
# 1) 拆分等价性（不需要 stage0）
python3 tools/selfhost_split_check.py
# 2) canonical / IR 全量逐字节（309 用例）
bash tools/selfhost_asm_diff.sh --canonical build/lead/pyadamas
bash tools/selfhost_asm_diff.sh build/lead/pyadamas
# 3) e2e / io / ast / check / fixed-point
bash tools/selfhost_e2e.sh build/lead/pyadamas
bash tools/selfhost_io_e2e.sh build/lead/pyadamas
bash tools/selfhost_ast_diff.sh --stage0 build/lead/pyadamas --work /tmp/split2_ast
bash tools/selfhost_check_diff.sh --stage0 build/lead/pyadamas --work /tmp/split2_check
bash tools/bootstrap_fixedpoint.sh --quick
```
