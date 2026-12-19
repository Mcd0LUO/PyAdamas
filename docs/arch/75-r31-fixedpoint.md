# R31 fixed-point 雏形：stage0→stage1 已验证，stage2 缺口实测

> 基线 `155c0e2e`，worktree `p39-bootfp`，2026-12-11。stage0 = 主仓库 `build/lead/pyadamas`
> （`pyadamas 0.952`，sha256 `49b80bad…`，未在本轮构建 C++）。本轮**只加 tools 脚本 + 本文件**，
> 零 C++/runtime/codegen 改动（按 AGENTS §2/§4：不需要 suite/difftest/ASan 闸门）。

对应工具：`tools/bootstrap_fixedpoint.sh`（一键 stage0→stage1→stage2 探针）。

## 0. 结论（先看这个）

| 目标 | 结果 |
|---|---|
| **stage1 = stage0(pa 写的编译器源码)** | ✅ 已达成：拼接 8314 行 → stage0 `-O2` 冷构建 ~1.39s → `pa_stage0`（2.84MB） |
| stage1 功能等价 | ✅ **40/40** 用例：stdout+退出码同时等于 CPython 与 stage0 `build -O0` 产物；`.s` 两次发射逐字节 40/40 |
| stage1 产物逐字节（fixed-point 前置） | ✅ canonical 全链 **IR 29/29、asm 29/29 逐字节**（15970 行 asm，0 diff） |
| **stage2 = stage1(pa 写的编译器源码)** | ❌ **不可达**：native/canonical/auto 三档均 fail-closed 拒绝（rc=2、0 字节产物）；8/8 selfhost 模块均不可编译 |
| 首个 blocker | native：`unsupported annotation: ArgRec`（`parser.py` 的 `make_arg(...) -> ArgRec`）；canonical：`annotation Name(str)`（lower 只认 int/bool） |

**一句话**：当前能到 **stage1**（且产物在 int 子集上与 stage0 逐字节一致），到 **stage2** 的差距
不是「再调一调」，而是 **native/canonical 子集要补运行期 I/O + str 数据面 + 类/容器/异常建模**
（量化缺口见 §4）——完整 fixed-point 不承诺日期，符合 docs/self-hosting.md §5 的风险口径。

## 1. 口径与命名（与 docs/self-hosting.md §6 对齐）

文档 §6 的词表与本脚本产物名的对应关系（避免歧义）：

| docs §6 | 本脚本 | 含义 |
|---|---|---|
| stage0 | `--stage0`（默认 `build/lead/pyadamas`） | 现有 C++ 编译器（唯一构建者） |
| stage1 | `<work>/pa_stage0` | stage0 编译 pa 写的编译器源码得到的**编译器二进制** |
| stage1 产物 | `results/s1_cases.tsv`、`.s` 文件 | stage1 编译 pa 用例得到的 asm / 可执行 |
| stage2 | `results/s2_probes.tsv`（探针） | stage1 再编译编译器源码；**当前不可达**，脚本记录 fail-closed 证据 |

链路：

```
selfhost/{parser,asm,lower,pa_compiler}.py
   └─ amalgamation（parser/asm 去尾部 main）─> pa_compiler_src.py
        └─ stage0 build -O2 ─> pa_stage0（= stage1 编译器）
             ├─ 编译 40 个 pa 用例 ─> .s ─> cc+rt.o ─> 运行（与 CPython/stage0 对比）
             ├─ --mode=canonical ─> IR/asm（与 stage0 ir/asm -O0 逐字节）
             └─ 编译自身 ─> ✗ fail-closed rc=2（stage2 探针；缺口见 §4）
```

## 2. 脚本用法与产物

```bash
# 从仓库根（worktree 亦可，脚本会回退到主仓库 build/lead）：
bash tools/bootstrap_fixedpoint.sh                  # 全量：40 用例 + 29 canonical + 探针，墙钟 ~32s
bash tools/bootstrap_fixedpoint.sh --quick          # 5 用例，~12s（验收下限）
bash tools/bootstrap_fixedpoint.sh --no-canonical   # 跳过 canonical 逐字节段
bash tools/bootstrap_fixedpoint.sh --stage0 /path/to/pyadamas --rt-o /path/to/rt.o
bash tools/bootstrap_fixedpoint.sh --work /tmp/bfp --json /tmp/bfp.json   # 保留工作目录
```

* **缓存隔离**：脚本把 `PYADAMAS_CACHE_DIR` 指到 `<work>/.stage0-cache`，每轮从冷缓存开始，
  因此耗时不随其它构建/其它代理的缓存状态漂移（stage0 的 progcache/modcache 都受这个变量控制）。
* **产物**：`<work>/pa_compiler_src.py`、`<work>/pa_stage0`、`<work>/results/*.tsv`、
  `results/census.json`；汇总 JSON 默认 `$TMPDIR/bootstrap_fixedpoint.json`。
* **JSON**：`schema/env/stages{s1_build,s1_functional,s1_canonical,s2_selfapply,gap_census}/verdict`；
  verdict 给 `reached_stage`（stage0/stage1/stage2）、`stage2_reached`、首 blocker、缺口摘要。
* **退出码**：0 = stage1 通过且 stage2 探针状态自洽（当前期望 rc=2 且无产物）；1 = 有失败/静默产物；2 = 环境错误。
* 负例（25 个 fail-closed 用例）由 `tools/selfhost_e2e.sh` 覆盖，本脚本不重复。

## 3. 实测（2026-12-11，48 核 Linux x86-64；stage0 同 §0）

> 注：测量时同机有其它代理并行负载，**耗时是指示值**（两次全量实测波动 ≤±10%）；
> 所有「一致/不一致 / rc / 产物 sha（用例 asm）」判定不受影响。

### 3.1 stage1 构建（s1_build）

| 指标 | 值 |
|---|---|
| 拼接源码 | **8314 行 / 281713 字节**（拼接 ~51–55 ms），sha256 `b7c14a83…`（路径无关的输入指纹） |
| stage0 `build -O2`（冷缓存） | **~1.4 s**（两次全量实测 1367 / 1392 ms） |
| 同路径冷重建 | **~1.4 s**（1403 / 1424 ms），二进制 sha **逐字节相同**（deterministic=1） |
| stage1 二进制 | 2839608 字节（sha 见下注） |

> 注：stage0 会把**入口源码路径**内嵌进产物（`__file__` 字符串），所以 `pa_stage0` 的 sha 随
> `<work>` 路径变化——不同 work 目录 2839592/2839608/2839616 字节都实测过；**同一路径**下重建逐字节
> 相同。fixed-point 比较应以**编译器产物（IR/asm）**为准，源码 sha `b7c14a83…` 才是稳定指纹。

### 3.2 stage1 功能等价（s1_functional）

| 指标 | 值 |
|---|---|
| 用例 | **40/40**：`tests/selfhost/e2e_cases` 36 个 + R30 真语料扫描 accepted 的 `tests/run` 4 个 |
| 双基准 | CPython stdout+退出码 **40/40**；stage0 `build -O0` 产物行为 **40/40** |
| `.s` 确定性 | 同一输入两次发射逐字节 **40/40** |
| 耗时 | 用例平均 compile **1744–2010 us**（parse+lower+emit）/ `cc -O0` **101–150 ms**（受同机负载影响）/ 运行 **13 ms**；asm 合计 9658 行 |
| 真语料 | `455_divconst_pow2`(620L) / `514_masked_outer`(741L) / `52_range_bounds`(805L) / `contract_typed_ok`(54L) 全过 |

### 3.3 stage1 产物逐字节（s1_canonical）

canonical 全链 = AST → `selfhost/lower.py`（忠实 stage0 IR 文本）→ `selfhost/asm.py`；ref 侧固定
与 `tools/selfhost_asm_diff.sh --canonical` 相同的 10 个简化开关（`PYADAMAS_NO_RA=1` 等，只影响
stage0 ref 的 `-O0` 形态）：

| 口径 | 结果 |
|---|---|
| 中间 IR vs stage0 `ir -O0` | **29/29 逐字节** |
| 最终 asm vs stage0 `asm -O0` | **29/29 逐字节**（合计 15970 行，0 diff） |
| 单例耗时 | ~4.2 s / 29 例（含 stage0 ir+asm 两次参考发射） |

这条是 fixed-point 的**产物确定性前置**：自举编译器在 int 子集上与 stage0 的输出完全同构；
stage2 一旦可达，两代编译器的 asm 可以直接逐字节比。

### 3.4 stage2 探针（s2_selfapply）

| 探针 | rc | 产物 | 首个拒绝原因 |
|---|---|---|---|
| `self:native`（stage1 编译自身） | 2 | 0 B | `pa_compiler: unsupported: unsupported annotation: ArgRec` |
| `self:canonical` | 2 | 0 B | `pa_compiler: unsupported: annotation Name(str)` |
| `self:auto` | 2 | 0 B | 同 native（canonical 失败后回退 native） |

逐模块探针（native 档，8/8 均 fail-closed、0 字节产物）：

| 模块 | 首个拒绝原因 |
|---|---|
| `lexer.py` / `frontend.py` | `statement leaf Import sys` |
| `parser.py` | `unsupported annotation: ArgRec` |
| `lower.py` / `pa_compiler.py` | `unsupported annotation: Node` |
| `desugar.py` | `unsupported annotation: Node` |
| `asm.py` | `unsupported annotation: EmitState` |
| `typecheck.py` | `unsupported annotation: Ty` |

判据：探针只接受两种自洽状态——**成功且产出 asm**（进展）或 **rc=2 且无产物**（fail-closed）；
其它（崩溃 / rc=2 却写了半成品）一律计入失败。当前 3 个 self 探针 + 8 个模块探针全部落在 fail-closed。

> 为什么 native 先报 `ArgRec`（而不是源码顺序第一处 `import sys`）：`Native.build` 先遍历模块
> 收集函数签名（`parse_sig` 就检查形参/返回注解），再发 `main`（顶层语句才撞 Import）——所以
> 报错顺序 ≠ 源码顺序。census 里另给「源码顺序第一处超子集构造」= 第 9 行 `import sys`。

## 4. 到 stage2 还差什么（缺口量化）

census 口径：用 CPython `ast` 静态统计拼接源码（8314 行 / 70982 AST 节点 / 383 函数 / 23 类），
与 `pa_compiler.py` 的 Native 子集（注解只认 `int/float/str/None/list[int]`，内置只认
`len/str/int/float/print/range`）对表。**只用于列缺口，不参与判定**。

### 4.1 语法/结构（259 处超出子集）

| 构造 | 处数 | 说明 |
|---|---|---|
| `Slice` | **144** | str/容器切片：`h[i+1:j]`、`src[a:b]`（parser/lexer/lower 到处都是） |
| `Raise` | 45 | `raise ValueError(...)` 的 fail-closed 报错路径 |
| `Tuple` | 36 | 多值返回/解包/`(a, b)` |
| `ClassDef` | 23 | `Tok`/`Node`/`UMap`/`Native`… 整个数据建模 |
| `Import` + `ImportFrom` | 5 | `import sys` / `from ... import` |
| `Dict` | 4 | 少量 dict 字面量 |
| `Try` | 2 | 少量 try/except |

值得注意：`Lambda` / `JoinedStr`(f-string) / 各种推导式 / `GeneratorExp` / `Yield` / `With` / `Match`
**均为 0** —— 自举源码风格已经很「子集友好」，卡点集中在**数据建模（类/容器）**与**字符串处理**。

### 4.2 注解（921/2447 超出子集）

Top：`Node` 260、`list[str]` 118、`list[Node]` 93、`bool` 70、`IrMod` 51、`IrFn` 46、`Ctx` 40、
`EmitState` 32…；其余是各类编译器自建类型。即：**除标量外的类型系统全部不可用**（无类类型字段、
`list[str]`、`bool` 注解）。

### 4.3 运行期 API / 内置

| 需求 | 处数 | native 现状 |
|---|---|---|
| `len` | 384 | ✅ |
| `str(x)` / `int(x)` / `float(x)` | 125 / 34 / 2 | ✅（窄口径） |
| `ord` / `chr` | 50 / 75 | ❌（词法分析必备） |
| `open` | 7 | ❌（读源码/写 .s 必备） |
| `.write` / `.read` / `.close` | 9 / 3 / 7 | ❌（编译器 I/O） |
| `.append` | 395 | ⚠️ 仅 `list[int]` |
| str 方法 `.find/.join/.split/…` | 25 / 13 / 4 | ❌ |

**结构性问题**：`pa_compiler` 编译出的程序当前**只能计算 + print**——没有文件读写、没有 argv、
连 stdin 都没有。因此「stage1 编译出一个编译器」这条链在子集层面就不闭合：编译器第一件事
就是读源码文件、写 asm 文件。这也是 stage2 的**第一优先缺口**。

### 4.4 其它 fixed-point 前置

1. **规模**：8314 行单文件 / 383 函数（拼接后）。子集扩展后需要让这种规模在编译时间/内存预算内。
2. **RC/内存**：native 后端不生成 RC（只分配不释放，见 selfhost/README §2 末）——短命用例没问题，
   长跑编译器会持续涨内存；stage2 前必须建模栈槽所有权。
3. **多模块**：pa 子集无 import，当前靠 amalgamation。正式 fixed-point 要么支持 import，要么把
   amalgamation 写进验收口径（脚本已按后者实现，且记录拼接源码 sha）。
4. **确定性**：asm 层已由 canonical 29/29 逐字节背书；但 stage0 内嵌入口路径会让**二进制** sha
   随构建路径变化（§3.1 注），fixed-point 比较应以 asm/归一化产物为准。

## 5. 下一步（按收益排序，均不改变本脚本接口）

1. **A（短线，直接解锁 stage2 探针价值）**：native 子集补 `ord/chr` + str 下标/切片 + `open/read/
   `write/close` + `len(str)` 之外的 str 方法；让「pa 写的小工具」先能读写文件。
2. **B（让缺口可回归）**：把 census 的 259 处构造 + 921 处注解变成「子集白名单」硬指标，
   每轮 R 记录下降数（本脚本已输出 JSON，可直接进 docs 数字）。
3. **C（stage2-lite，先跑通真实 fixed-point）**：先用**子集内可写的最小编译器**（如只处理
   int 表达式→asm 的小程序）跑通 stage1→stage2 的产物逐字节，再把同一条链迁移到完整编译器；
   本脚本的第 4 段探针结构可原样复用（成功分支记录 asm 字节数即可升级为 stage2 对比）。

## 6. 负结论 / 未验证 / 越界发现

* **完整 fixed-point 未达成**：stage2 探针 3/3、模块探针 8/8 均 fail-closed；不是「部分产物」，
  而是明确 rc=2 拒绝（无静默错值）。
* **未验证**：其它 stage0 版本/机器；`--o-level -O0/-O1/-O3` 未实测（脚本支持）；
  stage2 成功分支的后续对比逻辑未实现（当前只记录探针状态，避免留下不可测死代码）。
* **越界发现（未修，非本轮引入）**：stage0 的模块/程序缓存对「同内容、不同路径」的入口会复用
  首个构建产物，导致生成程序内嵌的 `__file__` 指向前一个路径。最小复现：
  `PYADAMAS_CACHE_DIR=$C` 下先 `build a/p.py` 再 `build b/p.py`（内容相同），后者运行打印 `a/p.py`
  （`PYADAMAS_NO_PROGCACHE=1` 仍复现 → 模块缓存键不含入口路径）。建议单独一轮修缓存键/路径语义。
* **本轮不改编译器**：无 runtime/codegen 改动，故未跑 suite/difftest/ASan；只新增
  `tools/bootstrap_fixedpoint.sh` 与本文件，`git status` 干净（提交后）。

## 7. 复现

```bash
# 全量（默认 stage0=build/lead/pyadamas；worktree 自动回退主仓库）
bash tools/bootstrap_fixedpoint.sh --json /tmp/bfp.json

# 只跑验收下限（≥5 用例输出一致）
bash tools/bootstrap_fixedpoint.sh --quick --json /tmp/bfp-quick.json

# 机器可读结论
python3 -c "import json;d=json.load(open('/tmp/bfp.json'));print(d['verdict'])"
```

JSON 关键字段：`verdict.reached_stage`、`verdict.stage2_reached`、`verdict.stage2_probes[*].first_error`、
`verdict.gap_census.top_unsupported_nodes`、`stages.s1_functional.summary`、`stages.s1_canonical.summary`。
