# 87 — R37 stage1 前端拼接 harness：L0–L3 确定性改名拼合 + 分层验收（stage0 基线 100%；canonical 0/4，首错 L0=G7 bytes、L1..L3=G1 list[Node]）

> 状态：R37 并行子代理 splice；分支 p46-splice；基线 a4d746d0（R35+R36 已合并；stage1 缺口探针见 85-r36-stage1-probe.md）。
> stage0 = 主仓库 build/lead/pyadamas（0.952，唯一构建者；本代理未构建 C++ 编译器，未改 src/ runtime/ backend/ opt/ selfhost/，未跑 ASan/difftest——只新增 tools 与文档）。
> 本轮新增：tools/selfhost_splice.py（拼合/改名/校验 + stage1 验收实现）+ tools/selfhost_stage1_frontend.sh（薄壳）+ 本文档。
> 复现：bash tools/selfhost_stage1_frontend.sh --hook-self-check --work /tmp/s1（全语料，本机 26–39s）。

## 0. 结论（先看这个）

| 口径 | 结果 | 证据 |
|---|---|---|
| 拼合合法性 | L0 1001 / L1 2954 / L2 4748 / L3 5743 行；L3 顶层重名 0；AST+token 双校验全部通过 | §2 |
| 与 probe 生成物一致性 | L0–L3 与 tools/selfhost_stage1_probe.py 的 gen_sources 产物**逐字节相同**（diff -q 四层全 SAME）；确定性：两次 gen 的 sha256 相同 | §2.1 |
| 4 个顶层重名 | Lexer/read_source/utf8_char 确定性改名（TokLexer/read_source_tok/utf8_char_tok）；main 由入口尾裁剪消除；--mains keep 时 main→main_tok/main_psr 改名同样 100% 对拍 | §2.2 |
| stage0 基线（tests/run 739 文件） | L0 tokens 739/739；L1 裸 ast same 681 / diff 53（desugar-scope，预期）；L2 ast 734/734；L3 tokens 739/739 + ast 734/734，全部逐字节 | §3 |
| pa_compiler canonical 分层 | **0/4 接受**。L0 首错 `call to unknown function bytes`（G7）；L1/L2/L3 首错 `list element type Node`（G1，pre-scan 先于语句） | §4 |
| stage1 判定钩子 | 已实现并**用 stage0 asm 代跑自检**：4 层 emit→cc 链接→全语料对拍全部里程碑达成（L1 裸 ast 为基线一致性口径，vs_stage0 681/53 为预期） | §5 |
| G 清单对接 | G1..G20 分层计数 + 最小 repro 状态：当前 canonical 已支持 5/20（G4 import/G5 sys/G6 ord/chr/G18 BoolOp/G19 str 下标切片）；层首错→G 映射可用 | §6 |

一句话：拼合 harness 本身已钉死（复现、确定性、AST/token 双校验、stage0 基线 100%）；stage1 判定逻辑在真实 pa_compiler 接受前就无法触发，已用「stage0 asm 当 stage1 后端」自检证明钩子正确。
pa_compiler 侧离 stage1 的下一步是 §6 的 G 清单：先把 L1/L2/L3 的 pre-scan 墙（G1 list[类] → G2 tuple → G3 dict[str,类]）放行，L0 则卡在 G7 bytes。

## 1. 方法与口径（可复现）

- 工具分层：tools/selfhost_stage1_frontend.sh（薄壳，参数透传）→ tools/selfhost_splice.py 的 stage1 子命令；纯生成/校验可单跑 `gen` 子命令（不依赖 stage0）。
- 只读 selfhost/lexer.py、parser.py、desugar.py 三个模块；所有拼合/改名/派生 driver 都写 work 目录（默认 mktemp，`--work` 指定）。不改 selfhost 主体源码。
- 语料：tests/run/*.py 共 739；stage0 tokens 全成功，stage0 ast 成功 734（5 个文件 stage0 ast 本身拒绝，跳过 ast 对拍）。
- stage0 基线二进制一律 `build -O2`；pa_compiler = parser(去 main) + asm(去 main) + lower + pa_compiler 拼合后 stage0 `build -O2`（13882 行）。
- stage1 钩子的产物：pa_compiler `--mode=canonical` 发射 .s（或自检时 stage0 `asm -O0`）→ `cc -O0 .s rt.o -lm -lpthread -ldl` → 全语料运行，stdout 与退出码逐字节比较。
- 机器：本机 Linux x86-64（48 核，--jobs 默认 8）；时间随机器/负载浮动。本代理一律用主仓库唯一构建者产出的 stage0，未自行构建 C++。

## 2. 拼合与确定性改名

### 2.1 分层（每层独立分配名字，driver 用 @module.name@ 占位符解析）

| 层 | 组成 | 行数 | 顶层名 | 重名 | stage0 build | 驱动模式 |
|---|---|---|---|---|---|---|
| L0_lexer | lexer + tokens driver | 1001 | 9 | 0 | 225 ms | tokens |
| L1_parser | parser + 裸 ast driver（无 desugar） | 2954 | 29 | 0 | 794 ms | ast_raw |
| L2_frontend | parser + desugar + ast driver | 4748 | 101 | 0 | 1526 ms | ast |
| L3_full | lexer(改名) + parser + desugar + 双模 driver | 5743 | 109 | 0 | 1704 ms | tokens / ast |

改名的确定性规则（不依赖固定名单）：

1. 顶层绑定 = 模块级 ClassDef/FunctionDef/Assign/AnnAssign 目标名；依次按**逆拼接顺序**分配（desugar → parser → lexer），即依赖方先占名字，被依赖/更早的模块在冲突时改名。
2. 冲突命名：首字母大写的类/函数 → `<Tag><Name>`（TokLexer）；其余 → `<name>_<tag>`（read_source_tok / utf8_char_tok / main_tok）；候选若仍冲突则追加数字。候选名还会避开模块内全部标识符，保证逆变换校验无歧义。
3. 同层 `from parser import ...` 行整行去掉（同文件名字直接可见）；被 import 的名字按源模块的最终名解析（当前 parser 名字都保留原名，无需改写）。
4. driver 的模块引用写成 `@lexer.Lexer@` 这类占位符，按该层最终名字替换；`gen` 会拒绝任何未解析的占位符。

### 2.2 4 个顶层重名与解法

| 重名 | 解法 | 证据 |
|---|---|---|
| Lexer / read_source / utf8_char（lexer.py 与 parser.py） | 改名（TokLexer/read_source_tok/utf8_char_tok） | L3 AST+token 双校验通过；全语料 100% |
| main（lexer.py 与 parser.py 各自的入口） | 默认裁掉模块尾 `def main` 及入口调用（同 probe §3 口径）；`--mains keep` 改名为 main_tok/main_psr | 见 §2.3 |

### 2.3 改名校验（AST + token 双校验）与 keep-mains 变体

- **token 校验**：原名/新名都归一化成同一个标记，改名前后 token 序列（类型+字符串）必须逐 token 相同——证明只改了目标 NAME，没有误伤注释/字符串/子串/其他标识符。
- **AST 校验**：对改名后模块的 AST 做逆变换（Name/def/class 名），`ast.dump(include_attributes=False)` 必须与改动前的 AST 完全相同——证明改名保持语法结构与作用域引用一致。
- 作用域感知：模块/函数/类/推导式/闭包分别建 scope；只改解析到模块级绑定（或 `global` 声明）的 Name，局部变量、形参、类属性、属性访问（self.x）都不动。三模块当前都无 global/lambda/推导式，但改名器按通用规则实现了这些分支。
- `--mains keep` 变体实测：L0/L1/L2/L3 = 1011/2964/4758/5763 行，顶层重名 0；L3 改名记录 = utf8_char/read_source/Lexer/main×2；4 层全部 stage0 编译通过；全语料对拍与默认口径完全一致（739/739 tokens、734/734 ast、L1 681/53）。这说明**改名字典本身**能正确处理包括 main 在内的 4 个重名。

### 2.4 与 probe（docs/arch/85 §3）的关系

- 本轮的 L0–L3 生成物与 tools/selfhost_stage1_probe.py 的 gen_sources 产物逐字节相同（`diff -q` 四层全 SAME；行数 1001/2954/4748/5743 一致）。即 probe 证明过的拼合+driver 基线被独立实现复现，不是复制粘贴 probe 的生成逻辑：本实现是通用「顶层绑定扫描 + 冲突分配 + 作用域改名 + 占位符 driver」，probe 是写死 RENAMES + 文本正则。

## 3. stage0 基线（tests/run 全语料，逐字节）

| 层:模式 | ref 文件数 | ok/same | bad | run_err | 口径 |
|---|---|---|---|---|---|
| L0_lexer:tokens | 739 | 739/739 | 0 | 0 | 必须 100% |
| L1_parser:ast_raw | 734 | 681/681 | 53 | 0 | 裸 ast，desugar-scope 差异为预期（与 probe 一致） |
| L2_frontend:ast | 734 | 734/734 | 0 | 0 | 必须 100% |
| L3_full:tokens | 739 | 739/739 | 0 | 0 | 必须 100% |
| L3_full:ast | 734 | 734/734 | 0 | 0 | 必须 100% |

- 基线判定（脚本退出码 1 的唯一条件）：L0 tokens、L2 ast、L3 tokens+ast 必须 bad=0；L1 只报告 same/diff，不参与失败判定。
- L1 的 53 个 diff 全部来自未做 desugar 的 lambda/生成器/装饰器/推导式类文件（如 12_lambda、19_comprehension、21_decorator），L2 已全对上，属预期而非拼合缺陷。

## 4. pa_compiler canonical 分层（当前 0/4）

| 层 | rc | 接受 | canonical 首错 | 疑似 G |
|---|---|---|---|---|
| L0_lexer | 2 | 否 | unsupported: call to unknown function bytes | G7 |
| L1_parser | 2 | 否 | unsupported: list element type Node | G1 |
| L2_frontend | 2 | 否 | unsupported: list element type Node | G1 |
| L3_full | 2 | 否 | unsupported: list element type Node | G1 |

- 与 85 文档 §3.1 的差异：85 记录 L0 首错为 `statement leaf Import sys`，本轮实测已前移到 `call to unknown function bytes`——因为基线 a4d746d0 已并入 R36 的 import/ord/chr/str 下标切片/BoolOp（canonical 153/153），L0 的 import 与 ord/chr 墙已过。这是「探针数字随 l1c/l1d 进展变化」的直接证据，说明本脚本适合当分层进度表用。
- L1/L2/L3 仍是 pre-scan 的 `list[Node]` 墙（parser.py:32 Group.kids），与 85 §3.1 一致；G1/G2/G3 批（pre-scan 放行）落地后，预期首错前移到 L1/L2/L3 的语句级缺口（如 G7 bytes / G8 file / G9 u64）。
- pa_compiler 失败一律 exit 2 且不产出 .s（fail-closed），脚本记录 rc + stderr 首行 + 是否产出 asm。

## 5. stage1 验收钩子（判定逻辑已自检可用）

### 5.1 判定规则

层被 canonical 接受后自动执行：

1. `pa_compiler <layer> stage1/<layer>/layer.s --mode=canonical`；
2. `cc -O0 -o layer.bin layer.s <stage0目录>/rt.o -lm -lpthread -ldl`；
3. 该层每个驱动模式跑 tests/run 全语料，与两个参照逐字节比较：
   - **vs_baseline**：同源 stage0 `build -O2` 基线二进制的输出（证明 pa_compiler 对该层代码的 codegen 与 stage0 一致）；
   - **vs_stage0**：stage0 `tokens`/`ast` 原生 dump（语义里程碑；语义模式必须 0 bad）。
4. 里程碑：语义模式（tokens/ast）要求 vs_baseline 与 vs_stage0 均 100% 且无运行错误；裸 ast 模式（L1）只要求 vs_baseline 100%（vs_stage0 的 desugar-scope 差异为预期）。
5. `stage1-frontend` 达成 = L3_full 被接受 **且** L3 的 tokens/ast 里程碑均达成（`--require-stage1` 时未达成返回 1）。

### 5.2 自检（当前 0/4 接受，用 stage0 asm 代替 pa_compiler 产物跑同一钩子）

`--hook-self-check`：对 L0–L3 用 stage0 `asm -O0` 发射 .s（而不是 pa_compiler canonical），下游 cc 链接、全语料对拍与判定代码完全相同。结果：

| 层 | emit | link | vs_baseline ok/bad | vs_stage0 ok/bad | 里程碑 |
|---|---|---|---|---|---|
| L0_lexer | ok | ok | 739/0 | 739/0 | 达成 |
| L1_parser | ok | ok | 739/0 | 681/53（预期） | 达成 |
| L2_frontend | ok | ok | 734/0 | 734/0 | 达成 |
| L3_full | ok | ok | 1473/0（tokens 739 + ast 734） | 1473/0 | 达成 |

这证明判定逻辑在「某层一旦被 canonical 接受」时可以自动完成里程碑判定；同时也证明拼合件本身在「换后端 emit」后行为不变。

## 6. G 清单对接（G1..G20）

脚本复用 tools/selfhost_stage1_probe.py 的 FEATURES/SYMPTOMS/CASES/Census，不复制缺口定义：

- `g.counts`：每层的 G 计数（口径 = 拼合后实际交给 pa_compiler 的源，probe.Census 统计）；
- `g.status`：55 个最小 repro case 的 canonical 状态（已支持/缺，按 G 分组）；
- `g.blockers`：每层 canonical 首错 → 疑似 G（SYMPTOMS 子串 → counter → G 列表）。

当前（a4d746d0）状态：

| G | 状态 | case | 说明 |
|---|---|---|---|
| G4 import sys / G5 sys API / G6 ord/chr / G18 BoolOp 堆值 / G19 str 下标切片 | 已支持 | 8/8 | R36 l1b 已进 canonical |
| G13 str 方法/format/f-string spec | 部分 | 2/5 | endswith/rfind 等已支持，join/format/fstring spec 仍缺 |
| 其余 14 项 | 缺 | 0/… | G1 list[类] 118 首现 parser.py:32；G12 str 比较 864 最大 |

层首错映射：L0 → G7；L1/L2/L3 → G1。

计数口径注意：本表 G count 是**分层口径**（拼合时裁掉了模块 main/入口尾），与 85 文档 §5 的 count 列（原文件口径）有±几的差异（例：G6 ord/chr 116 → 114，因 parser main 里 2 处 chr(10) 被裁；G12 872 → 864；G19 146 → 142）。做进度对比时以最小 repro 状态 + 层首错为准，别拿两个口径直接相减。

## 7. 负结论 / 风险 / 未验证

负结论（别再走）：

1. 直接 cat 三个模块不合法：4 个顶层重名；main 不能只改名了事——保留模块 `def main` 时尾部 `main()` / `if __name__` 会在拼合文件加载时执行（语义破坏），所以默认口径必须裁入口尾，改名字典只用于验证 renamer 本身。
2. 不能靠「正则词边界替换」改名：会误伤字符串/注释/属性；必须作用域感知（本实现只改解析到模块级绑定的 Name，并用 token+AST 双校验兜底）。
3. stage1-frontend 不能靠 native 后端：0/4 接受、首错 CLASSDEF/ArgRec（85 §3.2），本 harness 只走 canonical。
4. G 清单计数不能跨口径混用（见 §6 末）；method:UNSUP 列仍是噪声（自方法），不要当缺口。

风险 / 未验证：

- pa_compiler 被接受后的 **emit 分支当前未在真实层触发**（0/4）。其下游 cc 链接+对拍与 §5.2 自检共用同一代码路径，但 pa_compiler canonical 对真层的 .s 正确性要等第一次 accept 才能首次验证。
- `--hook-self-check` 用 stage0 asm 代替 emit，只能证明判定逻辑与下游链路，不证明 pa_compiler canonical 的发射结果。
- 基线二进制用 `-O2`、钩子产物按 `-O0` 链接（与 selfhost_e2e 口径一致）；本层语料未触发优化档差异，但 stage1 正式验收建议保持同样口径。
- 只覆盖 stdout+退出码逐字节；未比 stderr/退出码之外的信号（如 panic 文本）。
- 语料只有 tests/run 正例；未纳入 tests/strict 反例与 tests/selfhost 语料。
- 未跑 ASan/difftest/checkall：本轮只新增 tools 与文档，未动 src/runtime/backend/opt/selfhost（按 AGENTS.md §3/§4 不需要）；未构建 C++ 编译器。

## 8. 复现命令与工件

    bash tools/selfhost_stage1_frontend.sh --hook-self-check --work /tmp/s1   # 全语料 26–39s
    bash tools/selfhost_stage1_frontend.sh --corpus-limit 30                  # 快速自检
    bash tools/selfhost_stage1_frontend.sh --require-stage1                  # 最终闸门（未达成返回 1）
    PYADAMAS_STAGE0=/path/to/pyadamas bash tools/selfhost_stage1_frontend.sh
    python3 tools/selfhost_splice.py gen --work /tmp/g --mains keep         # 只生成+校验（不依赖 stage0）

工件（$WORK）：amal/L0_lexer.py..L3_full.py、drivers/*.py、manifest.json、bin/（stage0 基线二进制）、pa_compiler_src.py、pa_compiler、pa_attempts/、stage1/（钩子产物）、gcases/、report.md、summary.json。
本机实跑：stage0 0.952；全语料 739 文件；4 层 stage0 构建 225/794/1526/1704 ms；pa_compiler 13882 行构建 3.4s；全流程 26–39s（负载波动）。
