# 自举（Self-hosting）路线：缺口审计、分阶段计划与验收口径

> 归档：原 `docs/self-hosting.md`（2026-12-18 归档）。当前文档入口见 [docs/index.md](../index.md) 与 [docs/testing.md](../testing.md)。

> 状态：2026-12-10，R11 轮（bootstrap 代理），基线 `fee5d019`。
> 本文所有「现状」数字都是在本轮树上实跑得到的；口径与复现命令见 §7。
> 性能数字不在这里重复，见 [arch/47-r10-results.md](../arch/47-r10-results.md)。

## 0. 目标定义

**彻底自举**：pyadamas 编译器（前端 / 类型检查 / IR / 后端 / 工具链）的**源码本身**
用 pyadamas 语言写成，并由 pyadamas 编译。最终形态是可复现的 fixed-point：

```
stage0 = 现有 C++ 编译器（引导器）
stage1 = stage0(pa 写的编译器源码)      # 第一次自编译
stage2 = stage1(pa 写的编译器源码)      # 第二次自编译
验收：stage2 与 stage1 的自举产物逐字节一致（或 §6 的等价口径）
```

**非目标**（本阶段）：

- 不是「兼容 CPython」：自举代码按 pa 的静态类型规则写，不要求跑未标注的 CPython 源码。
- 不是「自研汇编器 / 链接器」：汇编仍交给 GNU `as`/`ld`（见 [arch/00-overview.md](../arch/00-overview.md) §6）。
- 不要求 pya-lsp / 包管理等工具链在同一轮完成（AGENTS.md §0：它们排最后）。

**为什么值得做**：自举是「语言 + 标准库 + 编译器架构」缺口的最终压力测试；也是
「pyadamas 能写大程序」的唯一硬证明。它同时反过来服务当前目标：编译器要能编译
自己的规模，编译速度/内存/确定性都必须先达标。

## 1. 现状实测（2026-12-10，`build/lead/pyadamas`，fee5d019）

### 1.1 四类语料的可检查率 / 可编译率

| 语料 | 文件数 | `check` 通过 | `build` 通过 | 结论 |
|---|---|---|---|---|
| A. pa 自编译标准库 `stdlib/*.py` + `stdlib/collections/*.py` | 52 | **52/52（100%）** | 作为模块被编译（非独立程序） | 自举源码本身无语言缺口 |
| B. 回归用例 `tests/run/*.py` | 696 | 692/696（99.4%） | 4 个 check 失败全部可 build | 4 个 `check` 假阴性：3 个 pathlib 用例的 check 口径 + 1 个门控用例（341 加 `PYADAMAS_LANG_GAPS=1` 即过） |
| C. 仓库 CPython 工具 `tools/*.py`（15 个真实工具脚本） | 15 | **9/15（60%）** | **2/15（13.3%）** | 自举工具链的第一道坎：**真实 Python 工具几乎编不动** |
| D. CPython 3.14 标准库（前端基线，626 文件） | 626 | syntax **626/626**、default **504/626**、old 506/626、imports **173/626** | — | 数字来自 [docs/index.md](../index.md) 2026-12-07 口径（本轮未重跑）；imports 口径 27.6% 是「真实 Python 代码能进到类型检查」的上界 |

命令见 §7。A/B 说明：**pa 自己产出的源码已经 100% 自洽**；真正的缺口全在「真实
Python 工具怎么写」（C）与「真实 CPython 代码前端覆盖面」（D）。

### 1.2 特性探针矩阵（写编译器/工具必需的语法与库）

探针脚本 = 最小可编译程序，`build` + 运行对拍 CPython。

| 能力 | 现状 | 证据 |
|---|---|---|
| `@dataclass` 基本（字面量默认、`__init__`/`__repr__`/`__eq__`） | ✅ | `tests/run/351_dataclass.py` |
| `field(default=...)` / `field(default_factory=list)` | ✅ **本轮落地（v2）** | `tests/run/dataclass_field_factory.py` |
| `@dataclass` 的类类型字段 / `list[Node]` 元素 | ❌ 明确报错 | `tools/audit_dict_writes.py:105`（`field 'events' has an unsupported annotation`） |
| `dataclass(frozen=True)` | ✅ **R14 落地（v3：接受标记，不可变不静态强制）** | `tests/run/dataclass_v3_frozen_const.py` |
| 常量表达式默认值（`1 << 62` 等）/ 裸容器字段 | ✅ **R14 落地（v3）** | 同上 |
| dataclass 继承 / kw_only / order | ❌ 明确报错 | v1/v3 负面清单（tests/fail/353-358） |
| `enum` 成员 `.value` / `.name` / `Enum(1)` / 迭代 | ❌ 成员是 int 类属性，`.value` 报 `'int' object has no attribute 'value'` | 探针 `p2_enum.py` |
| `typing.Protocol` / 泛型实例化 | ❌ 只做桩（PEP 695 语法可解析、类型参数未建模） | [stdlib-gaps.md](stdlib-gaps.md) typing 行 |
| `Optional` 窄化（`if v is None: return`） | ✅ | 探针 `p4_optional.py` |
| `Optional` 窄化（`if v is None: v = <非 None>` 之后） | ❌ 仍报 `object of type 'list[int] | None' has no len()` | 探针 `narrow.py`；`tools/audit_dict_writes.py` 13 处 |
| `typing.Any` 形参 / 变量 | ✅ | 探针 `p5_any.py` |
| `__slots__` | ✅（作为普通类属性接受） | 探针 `p6_class_slots.py` |
| f-string / `.format()` / `%` 格式化 | ✅ | 探针 `p3_format.py` |
| 生成器 / 协程 / 异常层级 / `with` / 装饰器 / 闭包 | ✅ | README + `tests/run`（README 支持清单） |
| `from __future__ import annotations` | ⚠️ `check` 放行（记「未编译构造」）；`build` 报 `cannot find module '__future__'` | 3/15 工具文件（audit_dict_writes / check_config_registry / gen_config_registry） |
| `pathlib`（`build` 口径） | ✅ | `tests/run/85_pathlib_ops.py`、`560_pathlib_pysig.py` |
| `pathlib`（`check` 口径） | ❌ `Path(...)` 被推成 `float`，全部属性/`/` 报错 | 3 个 `tests/run` 用例的 check 假阴性 |
| 标准库接口面（`os.path.relpath`、`subprocess.run(stdout=)`、`json.dump(file)`、`Path.read_text(encoding=)`） | ❌ 缺 / 形参面窄 | `tools/check_docs_links.py:57`、`as_profile.py:34`、`codon_cmp.py:68`、`gen_config_registry.py:48` |
| `list.extend(generator)` | ❌ `expects a list` | `tools/check_pass_order.py:100` |
| 跨模块接口契约（被 import 的模块导出必须标注） | ⚠️ 设计如此，但诊断对自举不友好 | `tools/check_doc_numbers.py` 导入 `check_pass_order.py` 时报 29 条「导出类型未知」 |

**R14（selfhost3，`build/r14` 实测）**：dataclass v3 落地（`frozen=True` 接受、
常量表达式默认值、裸容器/Any 字段）后，tools 语料错误聚类 **46 → 43** 条
（2 条 `frozen` 装饰器选项 + 1 条非字面量默认清零；裸容器字段放行后暴露
1 条 `_count_by` 单态回填的洞别名错误）；`tests/run` 新增
`dataclass_v3_frozen_const.py`（CPython 逐字节），`tests_run` check 703/704。
tools `check` 仍 11/15：剩余簇是 29 条跨模块契约 + 12 条 tuple 属性传播，
两者都需要改类型检查核心（不在 dataclass 展开层）。

## 2. 缺口 Top 清单（按「写编译器/工具被它卡住的概率」排序）

### P0（不解决就写不动工具链）

1. **`__future__` 空模块**：3/15 工具直接死在 import。成本约半天（`stdlib/__future__.py`
   + `kModuleTable` 一条 + 对 `annotations` 声明「注解已是编译期静态」的语义说明）。
   **建议下一轮第一项**。
2. **dataclass 字段能力**：类类型字段 / `list[Node]` / `Optional[T]` 字段 / frozen。
   AST/编译器代码的默认建模手段；当前 `dc_field_type_ok` 只允许标量+标量容器。
   成本 1–2 天（`src/typecheck/dataclass.cpp` 放宽 + repr/eq 的静态化路径需与
   lang_gaps 门控的 ReprAny 探针协同）。
3. **Optional 窄化缺口**：`v = d.get(k); if v is None: v = <非 None>; use(v)` 这种
   「守卫分支内赋值」模式不会窄化（最小复现见 §7）。这是 15 个工具里最大的单点
   （13 处错误集中在一个文件），也是编译器代码（符号表/缓存查表）最常见的形状。
   成本 1–2 天（`src/typecheck/narrow.cpp`：分支内对同一槽赋非 None 值后，出口
   类型按「无 None」合并）。
4. **标准库/接口面小项**：`from __future__` 之外的 `os.path.relpath`、
   `subprocess.run(stdout=)`、`json.dump(file)`、`Path.read_text(encoding=)`、
   `list.extend(iterable)`。均为小改动，建议打包成「工具链可用性」一轮。
5. **跨模块契约诊断**：自举编译器必然多模块，导出必须全标注（这是静态语言接口
   契约的正确方向）；但当前诊断把「未标注的导出」报成 0:0 的模块级错误，且提示
   「动态值待 Any 支持后标 Any」——自举代码需要精确到符号/行号，否则迁移成本高。

### P1（能写，但写起来贵/易错）

6. **enum 语义**：`Kind.ADD.value` / `.name` / `Enum(1)` / 迭代。编译器 token 种类
   的标配。当前 enum 成员只是 int 类属性；需要类似 dataclass 的编译期建模
   （或 `src/typecheck/enum.cpp` 扩展），成本 2–3 天。
7. **泛型 / Protocol**：自举代码可以用「具体类型 + isinstance + Optional」绕过，
   但 visitor/符号表会啰嗦。**不阻塞 P0/P1**，放 P2 前的按需项。
8. **check/build 口径一致**：`check` 把 `pathlib.Path` 推成 `float`（见 §1.2），
   工具/CI/pya-lsp 都以 `check` 为门面；这属于「诊断正确性」而非语言能力。

### P2（自举工程化）

9. **编译速度与构建时间可预测性**：自举一次要 2–3 次全量自编译。当前实测的结构性
   问题（[arch/00-overview.md](../arch/00-overview.md) §1.3）：全缓存命中时 `toolchain_id()`
   内容哈希占 build Ir 97.9%（161ms→4.3ms 的 P0-1）；`as` 占整程序编译 40.3%；
   模块级并行缺失；大函数 opt 复杂度 n^2.2–2.6。自举把「单文件/单函数规模」放大
   一个量级，这些必须先在 P1 前收敛。
10. **架构**：`Lowerer` 30k 行、`typecheck.h` 扇入等（已 P1/P2 部分落地）。自举前
    需要「编译单元=模块」的契约与确定性 asm 输出（见 [arch/00-overview.md](../arch/00-overview.md)
    §3.2 P1 项）。
11. **内存与运行时**：编译器是分配密集型（AST/字符串/容器/异常），自举进程的
    RC/GC 行为、字符串/容器快路径、异常路径成本都要有实测预算。

## 3. 分阶段计划

每阶段都遵守现有纪律：独立 worktree、闸门全绿、默认开关可回退、判负归档。

### P0 — bootstrap-lite（1–2 轮，本轮已启动）

**目标**：用 pyadamas 写一个**真实工具**并进构建/CI 管线，证明「pa 能写工具」。

- 候选：`tools/check_pass_order.py` / `tools/gen_config_registry.py`（纯文本+CLI），
  或 `tests/diff` 生成器类逻辑。先做「C++ 侧不替换、pa 侧对拍」的并行实现。
- 前置：§2 P0-1（`__future__`）+ P0-4 小项 + 必要时 P0-2/P0-3。
- 交付：`tools_pa/<tool>.py`（pa 源码）+ `tests/selfhost/` 差分夹具 + 一个 CI 脚本。
- 验收：同一输入两边输出逐字节一致（全仓库扫描）；脚本可回退；C++ 主树零改动。

### P1 — 前端自举（3–5 轮）

**目标**：`tokens` / `ast` 两个子命令由 pa 实现（词法→语法→稳定 dump）。

- 顺序：先 `tokens`（输入 626 文件语料，逐字节对拍 C++ 输出），再 `ast`。
- 前置：P0 全绿 + 模块契约 + 编译速度预算（单文件 ≤ stage0 的 3×）。
- 验收：`tests/*.py` 13 正例、`tests/fail/` 107 反例、CPython 626 文件四口径与
  C++ stage0 **逐字节一致**；pa 版 compiler 自身可被 stage0 编译并运行。

### P2 — 全自举（按季度，分 IR / typecheck / backend 三段）

**目标**：stage1/stage2 fixed-point（§6）。

- 前置：P1 + 泛型/Protocol 的取舍决定（建模或明确「自举源码不用」）+ IR/asm
  确定性契约 + 构建时间/内存预算入闸门。
- 交付：pa 版编译器源码树 + `tools/bootstrap_fixedpoint.sh`（stage0→stage1→stage2）
  + 差分套件（自举编译器跑 tests/run 696 / modules 57 / fail / strict）。
- 验收：§6 四条口径全过；12 基准输出逐字节一致；性能不劣于 stage0 的约定阈值。

## 4. 与其它路线的耦合（为什么现在做审计）

- **性能轮**（R3–R11）继续压 12 基准是对的：自举编译器的运行性能与编译产物性能
  是两件事，但**编译器的编译速度**是自举的硬前置（P2-9）。
- **架构轮**（arch/00-overview 的 P0/P1）与自举同向：模型归位、配置注册表、诊断 JSON
  都是自举编译器要直接使用的接口。
- **语言面轮**（lang-gaps lambda）应先清 P0 清单里的 1–4；dataclass field 本轮已清。

## 5. 风险与已知负结论

1. **自举规模压力**：编译器源码如果按 C++ 规模（~10 万行）重写，pa 前端/类型检查
   的「大程序」路径（单函数多块 opt、模块数、内存）会先爆——所以 P2 必须晚于
   架构/速度项；不要过早承诺全自举日期。
2. **泛型缺位**：真实前端代码大量使用泛型容器/visitor。绕行方案（具体类型 +
   isinstance + Optional）可行但会让源码比 CPython 版更啰嗦——这是**语言设计取舍**，
   不是 bug；若决定不做泛型，需要自举源码风格指南。
3. **确定性**：fixed-point 比较要求 asm/诊断/缓存键全确定。当前 asm 已走「逐字节」
   验收纪律，但 dict 顺序、模块并行（未来）是新增不确定源。
4. **不许作弊**：自举的 stage1 必须由 stage0 **真实编译**自举源码得出；禁止
   「预生成 C++ 桩 / 手写 asm / 特判自举源码」。验收用差分套件 + 源码审计。
5. **诊断契约**：自举后 `check` 的错误码/消息是 pya-lsp 的跨仓库契约
   （[error-codes.md](error-codes.md)），消息漂移会破坏工具链。

## 6. 验收口径（fixed-point）

1. **fixed-point**：`stage2 = stage1(compiler_src)` 与 `stage1` 的产物逐字节相同
   （在 asm 与链接确定性成立时直接比二进制；否则比归一化 asm + 行为等价，
   并记录差异原因）。
2. **差分**：自举编译器跑 `tests/run`（696）+ `tests/modules`（57）+ `tests/fail`
   （107）+ `tests/strict`，判定与 stage0 完全一致（含错误消息）。
3. **基准**：12 基准 + `tests/diff` 随机程序输出与 CPython/stage0 逐字节一致。
4. **预算**：自举全链构建时间、峰值内存写入闸门（阈值由 P1 实测后定）。
5. **闸门（R43 起）**：`bash tools/bootstrap_fixedpoint2.sh --fixedpoint`（或 `bash tools/checkall.sh --fixedpoint`）
   一条命令给出 P1==P2 + stage2==stage3 + 行为等价结论，并被 `checkall.sh --merge` 的 T4（自举编译器源码/
   生成器改动）与 T5（强制新鲜 + 全量等价）强制执行——自举源码一改就必须保持不动点，失败会打印哪一步失败与
   P1 vs P2 首差行。判据用 `tools/selfhost_splice.py gen` 生成的 **L5 拼合件**（与 R42 验收同源）；
   行为等价 = stage2 vs stage1 编译 e2e/基准抽样后 stdout+rc 一致（pa 不支持的基准显式 skip）。
   实测（R43 树）：冷跑 ~93s、同指纹缓存命中 ~1s，详见 `tools/README.md`。

## 7. 复现命令与最小复现

```bash
# stage2 fixed-point 闸门（R43：P1==P2 + stage2==stage3 + 行为等价；指纹缓存命中 ~1s）
bash tools/bootstrap_fixedpoint2.sh --fixedpoint

# 一键审计（本文件 §1 的三类语料；自定义编译器路径：tools/selfhost_audit.sh <pyadamas>）
bash tools/selfhost_audit.sh build/lead/pyadamas

# A. pa 自编译标准库可检查率
for f in stdlib/*.py stdlib/collections/*.py; do build/lead/pyadamas check "$f" >/dev/null 2>&1 || echo FAIL "$f"; done

# B. tests/run 的 check 通过率（4 个假阴性名单）
for f in tests/run/*.py; do build/lead/pyadamas check "$f" >/dev/null 2>&1 || echo FAIL "$f"; done

# C. CPython 工具语料（15 个）check/build 通过率
for f in tools/*.py; do build/lead/pyadamas build -o /tmp/t.out "$f" >/dev/null 2>&1 || echo BUILDFAIL "$f"; done

# D. CPython 3.14 标准库前端四口径（626 文件，耗时约几分钟）
bash tools/frontend_baseline.sh
```

最小复现（Optional 窄化缺口，§2 P0-3）：

```python
def find(d: dict[str, list[int]], k: str) -> int:
    v = d.get(k)
    if v is None:
        v = [0]
        d[k] = v
    return len(v)          # error: object of type 'list[int] | None' has no len()
```

## 8. 本轮落地（R11 bootstrap）

**dataclass v2：`field(default=...)` / `field(default_factory=...)`**

- 实现：`src/typecheck/dataclass.cpp`（编译期 AST 展开，不碰 runtime/对象布局）。
  - `field(default=X)`：X 必须是字面量；类体初值改写成 X 的副本（保留类属性口径）。
  - `field(default_factory=F)`：F = `list`/`dict`/`set`/`str`/`bytes` 或零参函数；
    合成 `param: Optional[T] = None` + `if param is None: self.f = <F()>`。默认参数
    只能收可序列化字面量（`typecheck_sig.cpp` 的 `literal_of`），所以用 None 哨兵；
    每个实例在 `__init__` 里拿到独立容器（CPython `default_factory` 语义）。
  - 跨模块：`Optional[T] = None` 走 default_lit tag 1（`ir/module.cpp` 既有编码），
    导入方构造自动填 None；`tests/modules/dc_dataclass` 覆盖（含缓存命中）。
  - 明确拒绝（诊断不变）：field 的 `init/repr/compare/hash/kw_only/metadata` 选项、
    可变字面量默认、`default_factory=tuple/frozenset`、工厂/字段类型不匹配。
- 用例：`tests/run/dataclass_field_factory.py`（CPython 3.14 逐字节对拍）；
  `tests/fail/355_dc_field.py` 更新为 `kw_only` 拒绝反例；
  `tests/modules/dc_dataclass` 追加跨模块工厂字段。
- 重查幂等：`ClassDef.dc_expanded` 标记（result-hint 重查会用新 TypeChecker 对同一份
  Module AST 再跑一遍 `classdef`）；展开只做一次，重查轮复用已注入方法与已改写类体，
  不重复展开、不重复诊断。
- 门控：沿用既有 `PYADAMAS_LANG_GAPS`（registry 已有、缓存键已有），**无新开关**；
  门控关时 `expand_dataclass` 不调用，产物逐字节不变。不用 field() 的程序合成 AST
  与改动前完全相同（只有 field() 分支是新增路径），因此既有 asm 不变。
- runtime 零改动 → 按 AGENTS §3 不需要全量 ASan；建议 lead 定点跑
  `tests/run/351_dataclass.py` 与新用例（普通 + `--asan`）。

## 9. R15（selfhost4）：导出面类型推导与 tuple 洞别名

> 基线 `3fbb6b9f`，worktree `p23-selfhost4`，私有构建 `/tmp/build-sh4/pyadamas`（未碰 `build/lead`）。
> 开关 `PYADAMAS_EXPORT_INFER`（默认开，`=0` 回退；已进 registry + 缓存键）。

### 9.1 落地两项（默认开）

1. **try/except 汇合后的类型收敛**（`src/typecheck/stmt_try.cpp`）：旧行为把 handler 的
   「入口 ∪ try 结束」回滚**写回同一个作用域**，try 内赋值的类型被并成 unknown 并泄漏到
   try 之后 —— `try: text = open(p).read() / except OSError: return 1` 是 tools 语料里到处
   都有的形状，导出函数的参数/返回类型由此一路退化成 unknown。现在每个 handler 从 try 正常
   出口出发回滚；try 之后的状态 = orelse 出口 ∪ **非终止** handler 出口（终止型
   return/raise/break/continue 不参与）。`=0` 回到旧行为。
2. **带洞类型（裸 `list` 等注解）的字段读隔离**（`src/typecheck/expr_attr.cpp`）：字段的
   Type 是类布局元数据，读 `obj.f` 旧行为直接返回同一 TypePtr；下游 `fill_hole` 是
   `*hole = *with` **原地改写**，于是 `Report.events: list` 的洞被一次无关的调用点回填成
   `tuple[ObjState, unknown]`。带洞时返回结构副本（洞也复制），字段元数据不再被推断改写。
   **R16 修正了隔离粒度**（见 §9.6）：类自身检查期内的读保持共享，检查期结束后的读才隔离。
   这是 12 条 `'tuple[ObjState, unknown]' object has no attribute 'is_write'` 的**真正根因**，
   不是 tuple 下标/属性传播缺口。实测（基线 + 本分支）：`def f(t: tuple[int, str])` 下
   `a = t[0]`/`b = t[1]` 与 `a, b = t` 解包均得到 int/str（`check` ok、`types` 显示
   `func(tuple[int, str]) -> int`），无需改动。

### 9.2 实测（`tools/selfhost_audit.sh /tmp/build-sh4/pyadamas`）

| 指标 | 基线 3fbb6b9f | R15 |
|---|---|---|
| tools check | 11/15 | **12/15**（`audit_dict_writes.py` 13 条错误清零） |
| tools build | 2/15 | 2/15（不变：剩余是 `__future__`/list.extend 等） |
| tests/run check | 706/707 | 706/707（341 门控用例，口径不变） |
| stdlib check | 52/52 | 52/52 |
| 契约错误（默认 check） | 29 | 27（余下全部来自 check 模式未解析 os/re/sys） |
| 契约错误（build 依赖模块） | 3 | **1** |
| 契约错误（check --imports） | 6 | **4** |

### 9.3 跨模块 ABI 正确性（实跑，CPython 3.14 逐字节）

`dep.py`（导出 `check_text(text)`/`extract_passes(text)`/`total(xs)`，`text` 来自 try 内
`open().read()`，`total` 的类型来自模块内 float 列表调用）+ `main.py`（跨模块调
`total([3.5, 4.25])` 等）：基线 build 报 5 条契约错误，R15 build 通过；运行输出
`4.0 / ['a','b','c'] / ['x','y'] / 7.75` 与 CPython 逐字节一致（含 float 元素列表）。

### 9.4 负结论（已回退，不再尝试的方向）

**check 模式对项目代码解析原生模块**（本想一举清零 29 条）：
- 全放行：tools check 11/15 → **5/15**（pathlib/subprocess/argparse/statistics 签名缺口），
  `tests/run` 706 → 703/707；
- 只放行 {os, re, sys}：tools check 仍 5/15（`module 'os' has no attribute 'path'` 等 73 条；
  os/sys 的接口表并不完整），`tests/run` 703/707（567_os_path_chain、csv_quoting、
  glob_match_escape）；根因是原生签名表缺口（`os.path.relpath`、`sys.exit(str)`、
  `Path.read_text(encoding=)` 等），不是解析策略问题。
- 因此 `src/driver/check.cpp` **回退为零改动**；想在 check 侧继续吃这 29 条，前置是补齐
  os/sys/pathlib/subprocess 的原生签名表（单独一轮）。

### 9.5 闸门（本分支实测）

- `PYADAMAS_EXPORT_INFER=0` vs 基线：111 个 tests/run 语料 asm **逐字节相同**（0 差异，3 skip）。
- 默认开 vs 基线：107 同 + **4 文件 asm 变**（350/482/119 等 try/except 密集用例）；这三个用例
  在 `tests/run_tests.sh` 过滤跑均 `ran ok`（350/482/119 全过）。
- `tools/difftest.sh` **全量 706 例：0 不一致**（O0 vs O2）。
- `tools/check_config_registry.py`：146 条注册、0 告警。
- 未跑全量套件/difftest/ASan（无 runtime 改动）；建议 lead 按常规闸门跑 full。

## 10. R16（selfhost5）：原生签名表补全 + check 模式原生解析

> 基线 `59bb543c`，分支 `p24-selfhost5`，私有构建 `/tmp/build-sh5`（未碰 build/lead）。
> 开关 `PYADAMAS_CHECK_NATIVE_SIGS`（默认开，`=0` 回退；`codegen=0` 已进 registry）。

### 10.1 落地

1. **check 模式解析原生模块**（`src/driver/check.cpp`）：项目代码导入原生模块时按
   声明式签名表建接口（与 build 同口径）；标准库扫描（626 语料）仍保持 unknown。
   `=0` 回到 R15 的「原生模块一律 unknown」。
2. **前端宽、后端严的缺信息放行**（`typecheck/`）：仅默认 check（`lenient_native()`，
   即 lenient_imports 且非 `--imports`）把原生签名表未覆盖的成员/关键字/形参类型
   不匹配降级成 unknown；build 与 `check --imports` 的诊断**不变**。
3. **pathlib.Path.read_text/write_text 的 encoding=/errors=**：类型检查 + 降级都真正
   支持（`stdlib/sigs/pathlib.pysig`）。运行期按 UTF-8 读写、不转码，因此只接受
   `encoding="utf-8"/None` 与 `errors=strict/replace/ignore`，其它值显式报错。

### 10.2 实测（`tools/selfhost_audit.sh`，本分支私有构建）

| 指标 | 基线 59bb543c | R16 |
|---|---|---|
| tools check（`EXPORT_INFER=0`） | 12/16 | **14/16** |
| tools check（`EXPORT_INFER=1`） | 13/16 | **15/16** |
| tools build | 2/16 | **3/16**（gen_config_registry 可编） |
| 契约错误（=0 / =1） | 29 / 27 | **6 / 4** |
| `check --imports` tools 错误总数 | 40 | **21** |
| stdlib check | 52/52 | 52/52 |
| tests/run check | 708/709 | 709/710（新增用例通过） |
| 既有 pathlib/os 用例 asm（9 个） | — | 与基线**逐字节相同** |

新增用例 `tests/run/pathlib_text_io_kw.py`（read_text/write_text 关键字 + os.getenv
Optional 窄化），CPython 3.14 逐字节对拍。

### 10.3 剩余缺口（本分支未清）

- `break` + `for/else` 的流敏感情形：`check_structure.py` 的
  `class_body`（循环内首次赋值 + for/else raise）返回类型仍未知，连带
  `split_members` 收 3 条契约错误。这是类型检查的 CFG 缺口，不是签名表。
- `check_pass_order.py` 的 `check_text` 返回类型未知（=0 时形参也未知）：
  依赖 `list.extend(generator)`/重查收敛，属推断缺口。
- **仍无运行期实现**：`os.path.relpath`、`Path.rglob`、`subprocess.run(stdout=/
  stderr=)`、`sys.exit(str)`。check 侧靠 10.1-2 的放行通过；build 侧仍是显式错误
  （不生成忽略参数的代码）。要真正可用需单独一轮补 runtime（`relpath`/递归 glob/
  fd 重定向/SysExitStr）+ 签名表。
- 顺带发现（baseline 也存在，未修）：`pa_path_read_text` 对非 ASCII 文本返回的
  `len(str)` 是 UTF-8 字节数而不是码点数（`"第一行"\nsecond\n` 得 17 而非 11），
  建议单独一轮修 + ASan 用例。

### 9.6 R16（exportfix）：weakref 段错误根因与默认开复审

> worktree `p24-exportfix`（基线 `59bb543c`），私有构建 `/tmp/b-ef/pyadamas`（未碰 `build/lead`）。

**根因（两个 bug 叠加）**：①字段读隔离把**定义类自身检查期**的读也克隆了。
`stdlib/weakref.py` 的 `WeakSet._purge` 定义在 `add` 之前：`for r in self._refs` 读到的
`list[洞]` 被克隆，元素类型收不到后面 `add()` 里 `self._refs.append(ref(obj))` 的细化，
`r` 停在带洞 unknown；②`r()` 因此不再走 `__call__` 槽的 vcall，而走泛化间接调用
`Call` → `call *(%r11)`（把实例头当闭包入口）→ 跳到非可执行地址（ASan: SEGV, PC at
non-executable region，寄存器全 0）。即类型推导丢精度 + unknown 被调者 ABI 只认闭包，
两者叠加才崩。

**修法**（`src/typecheck/expr_attr.cpp`）：隔离粒度改成「定义类检查期结束之后」——
`cur_class_ == ot->cls` 时返回共享 TypePtr（同类方法间推断仍靠别名收敛），其余读返回
结构副本（保留 R15 对 `Report.events` 类误报的修复）。单开关不变，`=0` 仍逐字节回退。

**实测（本分支，`PYADAMAS_EXPORT_INFER` 默认开）**：

| 项 | 结果 |
|---|---|
| `weakref_weakset` / `weakref_weakvaluedict`（普通 O1 + `--asan -O1`） | 输出逐字节正确，ASan 0 报错 |
| 全量 suite（`tests/run_tests.sh /tmp/b-ef /tmp/b-ef/pyadamas`） | exit 0，无 FAIL/DIFF（777 ran ok） |
| `tools/difftest.sh` 全量 | 708 例，0 不一致 |
| `tools/selfhost_audit.sh`（=1） | stdlib 52/52、tests/run 708/709（341 预存在，=0 同）、tools check **13/16**（=0 为 12/16，audit_dict_writes 13 条错误清零）、tools build 2/16 |
| 12 基准 + realistic 6 例 `asm -O2`（=1 vs =0） | **逐字节相同**（0/18 差异） |
| `weakref_weakset.py` asm（=0 vs `build/lead` 基线） | **逐字节相同** |
| stdlib asm（=1 vs =0） | 49 同 + 3 变（configparser/shutil/zipfile，try/except 密集；suite 覆盖） |
| `check_config_registry.py` / `check_structure.py` | 151 条注册 0 告警 / 结构预算通过 |

**结论**：可以默认开（本分支已改默认开；`=0` 逐字节回退）。残余风险：定义类检查期内的
字段洞仍可能被本类方法的调用点回填（与 R15 前同类行为一致）；若字段洞始终无人细化，
元素 unknown 上的调用仍会落到「unknown 被调者只认闭包」的通用限制上（与本开关无关）。
runtime 零改动 → 按 AGENTS §3 无需全量 ASan；建议 lead 跑常规 full 闸门 + 定点 ASan 两例。

## 11. R17（selfhost6）：分支合并定型、重查收敛与 `list.extend(iterable)` 降级

> 基线 `8d32edfc`，worktree `p25-selfhost6`，私有构建 `/tmp/build-sh6`（未碰 `build/lead`）。
> **无新开关**：三项都是默认行为修复（推断精度/重查收敛/降级补齐），不能用 `=0` 回退；
> 证据走全量 suite + difftest。

### 11.1 落地三项

1. **分支合并定型**（`src/typecheck/{tc_state.h,typecheck_decls.cpp,typecheck.cpp,stmt_forms.cpp}`）：
   `hoist_scope_bindings` 预扫描登记的函数局部名此前一律是 `t_unknown()` 占位；
   `stmt_if` 的分支合并会把「未赋值占位」的 unknown 也 join 进来，于是 `if c: v = <str>`
   的隐含 else 路径把 v 毒化成 unknown，导出函数的返回类型随之推不出来。修法：`Symbol`
   加 `hoisted` 标记（预扫描置位、`declare()` 赋值即清除），`stmt_if` 快照/恢复携带该标记，
   合并时跳过仍未定型的占位。模块级名字早有 `fresh_hole` 同类修法（0.55x），这是函数局部的对应物。
2. **重查收敛**（`src/typecheck/func.cpp`）：同一 AST 节点的嵌套函数（含生成器表达式脱糖的
   `__pyadamas$gen_N`）在形参回填/worklist 重查轮被再次检查时，原来按 AST `build_sig` 重建签名，
   把调用点推断出来的形参类型丢掉，重查变成空转；且新作用域里 def 名也没重新绑定。修法：
   `funcdef_impl` 优先复用 `func_infos_[&f]` 并重新 `declare` def 名。`check_text`（tools 语料）
   的 `errors.extend(genexpr)` 因此从 `tuple[list[str], list[unknown]]` 收敛到 `tuple[list[str], list[str]]`。
3. **`list.extend(iterable)` 降级**（`src/lower/method/method_containers.cpp`）：类型检查早就按
   `iter_elem` 放行任意 iterable，降级层只认 list/tuple，build 报「list.extend() expects a list」。
   现在 str/bytes/dict(键)/set/range/file/generator/unknown 复用 `value_as_list` 物化、用户类可迭代
   复用 `user_iter_to_list_v`，再走同一个 `RtFn::ListExtend`（零 runtime 改动）。

### 11.2 实测（本分支私有构建；`tools/selfhost_audit.sh`）

| 指标 | 基线 8d32edfc | R17 |
|---|---|---|
| tools check（`EXPORT_INFER=1`，默认） | 15/16 | **16/16** |
| tools check（`EXPORT_INFER=0`） | 14/16 | 14/16（`audit_dict_writes` 预存在） |
| 契约错误（=1 / =0） | 4 / 6 | **0 / 2** |
| tools build | 3/16 | **4/16**（`check_structure.py` 可编） |
| `check --imports` tools 错误总数 | 21 | **17** |
| stdlib check / tests/run check | 52/52 / 710/711 | 52/52 / 710/711（341 门控） |
| 全量 suite（`tests/run_tests.sh`） | — | 779 ran ok，exit 0，无 FAIL/DIFF |
| `tools/difftest.sh` | — | 710 例，0 不一致 |
| 12 基准 `asm -O2`（vs 基线） | — | 10 同 + 2 变（matmul/fannkuch，运行时输出逐字节相同） |

新增回归锚点：`tests/run/list_extend_iterable.py`（generator/tuple/str/bytes/range/dict/set 的
extend，CPython 逐字节）；`tests/modules/infer_contract/`（非入口模块的导出面契约：
`first_token` 依赖 ①、`tag_all` 依赖 ②，基线 build 报 2 条契约错误）。

### 11.3 未验证 / 风险 / 负结论

- runtime **零改动** → 按 AGENTS §3 无需全量 ASan；建议 lead 定点跑新用例（普通 + `--asan`）。
- 12 基准之外的语料 asm 变化范围未全量量化（推断更精确会改变局部变量降级路径）；suite/difftest 已覆盖语义。
- `break`/`continue`/`for-else` 的**出口状态 join** 本身未改：R16 记录的 `class_body` 未知根因实测是
  「分支合并占位毒化」而非 break 流敏感；`for` 的 break/else 出口仍沿用旧口径（循环体末端类型并入循环后）。
- R16 §10.3 的运行期缺口（`os.path.relpath`、`Path.rglob`、`subprocess.run(stdout=/stderr=)`、`sys.exit(str)`）未做。
- CPython 3.14 626 文件前端四口径未重跑（本分支未动前端）。
