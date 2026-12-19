# 165 — R72 自举默认 + 自动回退：覆盖矩阵与回归基线（2026-12-13）

> 任务：为「自举 seed（stage0 -O2 编 L5 产物）作为默认前端 + 失败自动回退 C++ stage0」建立可复现的覆盖矩阵、回退等价演练与正确性 bug 基线。
> 基线：master `fdf5cf8d`（R71 末）；本树 `/src/luo-proj/.wt/r72-fallback-matrix`（分支 `r72-fallback-matrix`）。
> 口径：除非标注「引用」，本文数字均为本树实跑（命令见 §7）。共享机多轨并行（矩阵窗口 loadavg 6.7），绝对墙钟只作同窗口参考。
> 相关：[162 R71 切换计划](162-r71-selfhost-switch-plan.md)、[163 R71 结果](163-r71-results.md)、[124 自举替换战役](124-selfhost-replace-cpp-plan.md)、[tools/selfhost_fallback_matrix.py](../../tools/selfhost_fallback_matrix.py)。

## 0. 结论（先看这个）

1. **覆盖矩阵（tests/run 767 例，本树实跑）**：C++ stage0 **767/767 全接受**；自举 seed canonical **接受 425 例（55.40%）**，其中**可汇编链接成可运行二进制 327 例（42.63% 全集 / 76.9% 接受集）**，**拒绝 342 例（44.59%，28 个 B 桶）**，**接受但产物不可链接 98 例（12.78%）**（97 例缺 stdlib 模块符号 + 1 例汇编错误）。
2. **自动回退覆盖**：需要回退才能跑的是 **342 拒绝 + 98 链接失败 = 440/767（57.37%）**；本树回退驱动抽样 **64 例（48 拒绝分层覆盖全部 28 桶 + 16 链接失败）实跑：64/64 回退产物 stdout+rc 与纯 C++ 逐字节全等，且 64/64 二进制 sha256 相同**。失败 pa 尝试的额外开销 median 25ms / p95 174ms / max 220ms（64 例合计 3.8s）。
3. **回退解决不了的 P0（正确性）**：327 例可运行 pa 产物中 **17 例（5.20%；全集 2.22%）stdout/rc 与 C++ 不同**（5 例 SIGSEGV、5 例未捕获异常 rc=1、7 例输出差异；2 例跨次运行不确定）。按契约口径归因：**12 例 lowering_divergence**（pa lower 自身语义与 C++ 不同，contract -O0 IR 也不逐字节）、**4 例 contract_mask**（contract `TYPE_TAGS=0` 口径下 IR 逐字节相同、contract build 行为==pa，**生产默认 -O2 的按需类型标签语义被契约口径掩盖**）、1 例 mixed。→ **默认切自举后这 17 例会静默错值/崩溃，回退不会触发**。
4. **-O2 档口径会变差**：若回退链按 M4 口径给 seed 传 `--opt-level=2`，canonical 接受降至 410、可运行 315、拒绝 357、P0 升至 **20**：204/263 两例改为 fail-closed（回退可拦），但新增 5 例 **pa -O2 发射/优化语义 bug**（非负 div/mod、取余强度削减、float 位模式、bytes 方法、线程循环崩溃）。
5. **结论与建议**：**回退通道本身已可用**（覆盖 57.4% 差异面、抽样全等、开销可忽略），但「默认自举 + 自动回退」**尚不能宣称正确性等价**：盲区是「pa 接受且可运行但语义错」的 2.2%（-O2 口径 2.6%），回退按定义不覆盖这类。建议：① 回退触发必须在 **canonical rc / 汇编 / 链接** 三处都检查（否则 98 例会变成坏产物）；② 本矩阵固化为 R72 起的每日回归基线（回退覆盖只许升、P0 清单只许减）；③ 默认切换前必须消除或显式冻结 P0 清单。
6. **负结论**：**M2/M4 的 canonical 契约口径不能外推为「生产默认语义等价」**——17 例 P0 中 4 例在 contract 口径下 IR 与 pa 逐字节相同、C++ contract build 复现 pa 的错误行为，差异来自生产默认开关（按需类型标签等）。

## 1. 口径与环境

| 项 | 值 |
|---|---|
| 机器 | Linux 7.0.0-44-generic x86_64；96 逻辑核；矩阵窗口 loadavg 6.71/4.60/4.54；多轨并行 |
| 树 | worktree `/src/luo-proj/.wt/r72-fallback-matrix`，base `fdf5cf8d`（= R71 末 master）；本轨 commit `db210391`（工具） |
| stage0 | 本树 `build/r72-fallback-matrix/pyadamas`（C++ Release；`pyadamas 0.952`；10,720,080B；sha256[:16] `9bcbe692b02b7fe9`） |
| L5（自举编译器全量拼合源） | `tools/selfhost_splice.py gen` → **82,513 行 / 3,214,271B**（sha256 `f757306bb8a0a587…`；与 162 文档的 82,043 行不同：R71 合入的 selfhost 改动 +635/−165 行） |
| seed（自举二进制 = stage1） | stage0 `-O2` 编 L5 → **21,483,448B**（sha256 `f7558443e0bf0d8e…`；L5 拼合 24.5s + seed 构建 20.9s） |
| rt.o | 本树 `build/r72-fallback-matrix/rt.o`（1,830,632B；sha256[:16] `dad3aa5342c0194f`） |
| as / cc | GNU assembler 2.46；cc (Ubuntu 15.2.0-16ubuntu1) 15.2.0 |
| 磁盘/TMPDIR | `TMPDIR=build/r72-fallback-matrix/tmp`（磁盘卷；`/tmp` 是 tmpfs，R69 曾写满） |
| 并行/超时 | 矩阵 `--jobs 16`（墙钟 15–20s，loadavg 6.7–12.2 窗口）；单例运行超时 20s（`timeout -k 2`）、编译/链接 120s；产物 stdout/stderr 各 16MB `ulimit -f` 上限 |

**判定口径（写死，便于复现）**：

- **C++ 接受** = stage0 `build -O2 -o <bin> <src>` 退出 0（按用户面 build 口径；R71 `corpus_report` 用 `ir -O0` 预筛，767 例中另有 2 例 `ir -O0` 拒绝但 build 接受：`340_exc_class_value.py` / `341_io_stringio.py`）。
- **pa 接受** = seed `<src> <out.s> --mode=canonical` 退出 0（= R71 覆盖口径）；**pa 可运行** = pa 接受后再 `cc -O0 -o <bin> <out.s> <rt.o> -lm -lpthread -ldl` 链接成功。
- **用例级编译开关**：镜像 `tests/run_tests.sh` 的 `run_test_extra_env`（只读文件头 8 行：type-tags/lang-gaps/loop-opt/bce/vdevirt/devirt-guard/inline-list/list-suffix/borrow/vt-isolate/strict-contract），两侧（stage0/seed）与运行环境都使用同一组开关。
- **基础环境**：继承的 `PYADAMAS_*` 全部剥离，只按用例头开关重建；`LC_ALL=C`。矩阵不使用 M2/M4 的 canonical 契约 ENV（那是 §4 归因实验的对照口径）。
- **行为对拍** = 两侧二进制各自运行一次（cwd=`build/r72-fallback/rundir`，超时 20s），比 stdout 逐字节 + 退出码；oracle = 用例内嵌 `# --- expect ---` 段（与 `run_tests.sh` 同解析口径）。

**与 R71 工具对账**（同一棵树、`tools/selfhost_corpus_report.py`，其 pa_compiler 由 stage0 `-O1` 现场构建）：

| 口径 | 数字 |
|---|---|
| corpus_report（R71 工具） | files=767、stage0_skip=2、accepted=**425**、ir_identical=351、asm_identical=344、rejected=**340**（193 组） |
| 本矩阵 | C++ build 接受 767；pa canonical 接受 **425**（= 可运行 327 + 链接失败 98）；pa 拒绝 **342**（= 340 + 被 R71 预筛掉的 2 例） |

两口径接受的 425 例完全一致；矩阵多出的 2 例拒绝正是 `ir -O0` 阶段被 R71 工具跳过的两例。**425/767 = 55.40% 与 R71 文档的 423/767=55.1% 同量级**，差异来自 R71 合入的 selfhost 改动与 2 例口径。

## 2. 覆盖矩阵（tests/run 767）

### 2.1 总表

| 状态 | 用例数 | 占全集 | 说明 |
|---|---|---|---|
| C++ stage0 接受 | **767** | 100% | 回退目标全部可用 |
| └ pa canonical 接受 | **425** | 55.40% | R71 覆盖口径 |
|   ├ pa 可运行（+cc 链接成功） | **327** | 42.63% | 行为对拍样本 |
|   └ pa 接受但链接失败 | **98** | 12.78% | 97 例缺模块符号 + 1 例汇编错误（见 2.3） |
| └ pa 拒绝 | **342** | 44.59% | 28 个 B 桶（见 2.2） |
| **需要自动回退才能跑** | **440** | **57.37%** | 拒绝 342 + 链接失败 98 |

行为对拍（327 例可运行）：**stdout+rc 相同 310（94.80%）、不同 17（5.20%）**；17 例 P0 见 §4。

### 2.2 拒绝原因（B 桶，28 桶；tests/run 342 例）

桶规则复用 `tools/selfhost_corpus_gaps.py` 的 `RULE_ORDER`/`classify_detail`（唯一来源，避免两套口径）。

| 桶 | 例数 | 能力缺口 | 代表用例（截断） |
|---|---|---|---|
| B99 | 38 | 未归因（规则表外首错，需人工补规则） | 见 matrix.json |
| B13 | 34 | 内建函数/函数值调用面（range/zip/enumerate/min/max/next/sorted…） | for_enumerate/for_zip 类 |
| B04 | 32 | import 模块（stdlib 模块/成员表） | math/os/json 使用者 |
| B07 | 22 | async/await | 118_suspend_expr 等 |
| B14 | 18 | str/bytes 方法面 | 方法面用例 |
| B18 | 17 | 运算/转换/窄化矩阵 | 混合数值/coerce |
| B21 | 17 | C 互操作（cimport/struct/指针） | 101/104/110 系列 |
| B22 | 16 | 语句特性（match/del/切片赋值/多目标） | 38_match 等 |
| B08 | 15 | 生成器 yield | 生成器/生成器表达式 |
| B17 | 15 | print/repr/sorted/sum 类型面 | print 容器/None |
| B19 | 14 | 名字解析缺口 | 未知名/全局未绑定 |
| B26 | 14 | 语言扩展（go/vthread/t-string/定宽类型） | 228_vthread 等 |
| B02 | 11 | 注解形态（显式但 ann_ty 不支持） | 340/341 等 |
| B15 | 10 | 容器类型面 | 容器注解/字面量 |
| B06 | 9 | 类体/类对象特性 | 类装饰器/字段默认值 |
| B05 | 8 | 类继承（布局/thunk） | 继承用例 |
| B20 | 8 | 类字段隐式类型推断（None join） | implicit field |
| B03 | 7 | from-import（模块成员表） | from-import 用例 |
| B09 | 7 | 嵌套函数/闭包 | 11_closure 等 |
| B16 | 7 | 迭代协议面 | for 解包/视图 |
| B01 | 5 | 缺注解形参/返回（推断缺口） | 推断风格语料 |
| B23 | 5 | 异常控制流（finally/跨异常区） | try/finally return |
| B29 | 5 | sys/time 内建模块成员面 | sys.float_info 等 |
| B11 | 2 | f-string 转换（!r/!s/!a） | f-string 用例 |
| B25 | 2 | with 语句/上下文管理器 | with open |
| B28 | 2 | 未建模常量（complex 等） | 428_join_complex |
| B10 | 1 | 推导式/lambda/集合字面量 | 120_comp_lambda 类 |
| B12 | 1 | 函数签名特性（默认值/kwonly/*args） | 03_functions 类 |

全量逐例清单（含每例首错文本）在 `build/r72-fallback/matrix.json` 的 `cases[].pa.bucket/detail` 与 `summary.buckets[].files`。

### 2.3 「pa 接受但不可运行」98 例：回退触发点必须在链接阶段

- **97 例缺 stdlib 模块符号**：canonical 发射引用了 `pyadamas$<mod>$v$0$...`（模块全局/init/ready），但 seed 目前只有 canonical 发射器、**没有 stage0 的模块编译/缓存/链接驱动**（R71 C9 的 CLI/driver 缺口），只链 `rt.o` 无法解析。典型：`100_linalg.py`（undefined `pyadamas$linalg$v$0$init` 等）、`105_stdlib_logging_stats.py`、`106_textwrap.py`、`114_base64.py`。
- **1 例汇编失败**：`any_callback_float_ret.py` → canonical 退出 0，但 `cc` 汇编报 `pa.s:1295: Error: operand type mismatch for 'movsd'`（pa 发射了非法汇编）。
- 结论：**回退判据只看 canonical rc 会漏掉这 98 例（12.78%）**，必须把 `as`/`cc` 的失败也纳入触发；本文回退演练（§3）按此实现并把 16 例链接失败纳入抽样。

## 3. 自动回退等价演练（②）

**回退驱动语义**（`tools/selfhost_fallback_matrix.py fallback`）：

1. 先试 pa：`seed <src> <out.s> --mode=canonical`；失败/超时 → 触发回退；
2. pa 成功则试链接：`cc -O0 <out.s> <rt.o> ...`；失败/超时 → 触发回退；
3. 回退 = stage0 `build -O2 -o <bin> <src>`；产物必须与「纯 C++ 路径」（独立目录、独立产物路径的 stage0 `build -O2`）逐字节比较 stdout+rc。

**抽样**：48 例「C++ 接受、pa 拒绝」按桶分层（每桶先 1 例、再轮转补足，覆盖全部 **28 个桶**）+ 16 例「pa canonical 接受但链接失败」（16/98 覆盖，含缺模块符号与汇编失败两类）。

| 指标 | 结果 |
|---|---|
| 样本 | **64**（48 reject + 16 link_fail） |
| stdout+rc 全等 | **64/64** |
| 回退产物 == 纯 C++ 产物 sha256 | **64/64**（stage0 build 确定性） |
| 回退触发分布 | `pa_reject=48`、`pa_link_fail=16`；`used=stage0` 64/64 |
| 失败 pa 尝试浪费耗时 | min 10ms / median **25ms** / p95 **174ms** / max **220ms**；64 例合计 3.8s |
| 演练墙钟 | 2.4s（jobs=8） |

**读法**：

- 回退路径等价性由构造保证（回退就是同一个 stage0 build），64/64 连二进制 sha 都相同；演练真正验证的是**触发检测健全**（没有把 pa 的半成品/失败产物当成功）与**无产物泄漏**（回退产物路径独立，失败 pa 的 `.s` 不会被误链接）。
- 回退代价可忽略：每例多付一次失败的 pa 尝试（median 25ms），相对 stage0 build（数十 ms）可接受。
- **本演练不能验证「pa 产物语义正确」**——那是 §4 的盲区；回退只在 pa 失败时兜底。

## 4. P0 清单：pa 接受但输出与 C++ 不一致（回退解决不了）

判定：pa canonical 接受且链接成功、可运行，stdout+rc 与 `stage0 build -O2` 产物不同，且 **C++ 产物与用例内嵌 expect 一致**（即错误在 pa 侧）。串行复核（`bugs` 子命令，排除 /tmp 固定路径并行干扰）17/17 复现。

**归因族**（用 canonical 契约 ENV 做对照实验，见 §1 口径）：

- `lowering_divergence`（12 例）：contract `-O0` IR 与 pa `.ir` **不**逐字节；contract build 行为等于 C++ → **pa lower 自身语义与 C++ 不同**。
- `contract_mask`（4 例）：contract `-O0` IR 与 pa `.ir` **逐字节相同**；contract ENV（`PYADAMAS_TYPE_TAGS=0` 等）下 C++ build **复现 pa 的错误行为** → **契约口径掩盖了生产默认（-O2 按需类型标签等）语义**；换生产默认即错。
- `mixed`（1 例）：contract 口径下也崩溃。

### 4.1 P0-1 语义 bug：float 标注变量被 for 目标重绑定时类型丢失（lowering_divergence）

用例 `tests/run/562_for_rebind_types.py`（首差 L7：C++ `1.0 2` vs pa `1 2`）。最小复现（`/tmp/p0_a.py`）：

```python
x: float = 0.0
for x in [1, 2]:
    print(x)
```

| 侧 | 输出 |
|---|---|
| CPython 3.14 / C++ `stage0 build -O2` | `1.0` `2.0`（rc 0） |
| 自举 seed canonical + cc | `1` `2`（rc 0，**静默错值**） |

根因证据（IR 首差）：C++ `global g0 x : float`；pa `global g0 x : int`，并在初始 `x = 0.0` 的 store 前插 `%7 = convert %6`（double→int）。pa 的类型推断让 for 目标的 int 绑定覆盖了显式 `float` 标注，后续 `print(x)` 走 int 打印；原用例跨轮 int/float 重绑定时还会打印 double 位模式（同类历史 bug 的静默错值形态）。`--opt-level=2` 不改变该行为。

### 4.2 P0-2 语义 bug：函数内嵌套 list 字面量判等退化为浅比较（lowering_divergence）

用例 `tests/run/container_eq_nested_unknown.py`（首差 L1：C++ `nested-eq True` vs pa `nested-eq False`）。最小复现（`/tmp/p0_b.py`；**注意必须放在函数里**，顶层版本不复现）：

```python
def nested_literal() -> None:
    inner: list = ['a']
    outer: list = [inner]
    print('nested-eq', outer == [['a']])
nested_literal()
```

| 侧 | 输出 |
|---|---|
| CPython / C++ `build -O2` | `nested-eq True`（rc 0） |
| seed canonical + cc | `nested-eq False`（rc 0，**静默错值**） |

根因证据（IR 首差）：C++ 槽位 `s0=list[unknown] s1=list[unknown]`（unknown 元素走运行期递归比较 `unknown_kind_value_eq`）；pa 槽位 `s0=list[list[unknown]] s1=list[str]`（按字面量推得过细），于是发射浅比较/直接判等而没走 unknown 递归路径 → False。同类：`139_class_decorator.py` 等 12 例 lowering 族。

### 4.3 P0-3 语义 bug：异构 list 字面量元素类型推窄，NaN 成员/计数/索引判等错（lowering_divergence）

用例 `tests/run/list_mixed_numeric_eq.py`（首差 L5：C++ `True 1 0` vs pa `False 0 ` + 未捕获异常）。最小复现（`/tmp/p0_c.py`）：

```python
nan = float('nan')
zs = [nan, 'x']
print(nan in zs, zs.count(nan), zs.index(nan))
```

| 侧 | 输出 |
|---|---|
| CPython / C++ `build -O2` | `True 1 0`（rc 0；同一 float 盒按对象同一性命中） |
| seed canonical + cc | `False 0` + `ValueError: value is not in list`（rc 1） |

根因证据（IR 首差）：C++ `global g1 zs : list[unknown]`；pa `global g1 zs : list[float]`——`[nan, 'x']` 的异构字面量被推成 `list[float]`，成员/计数/索引走浮点值比较（NaN≠NaN）而非 unknown 盒的「同一性快捷 + 数值比」路径。同类：`188_list_inline_buf.py`（打印出指针地址，跨次运行不确定）、`283_simd.py`（float 被按 int 打印）。

### 4.4 P0-4 契约口径掩盖：`isinstance` 对 object/unknown 值静默恒 False（contract_mask）

用例 `tests/run/isinstance_dynamic.py`（首差 L1：C++ `1 0 0 1` vs pa `0 0 0 0`；`isinstance_neg_branch.py` 同族且 SIGSEGV）。最小复现（`/tmp/p0_d.py`）：

```python
o: object = 1
print(isinstance(o, int))
```

| 侧 | 输出 |
|---|---|
| CPython / C++ `build -O2`（生产默认） | `True`（rc 0） |
| C++ `build -O2` + canonical 契约 ENV（`TYPE_TAGS=0`） | `False`（= pa 行为） |
| seed canonical + cc | `False`（rc 0，**静默错值**） |

根因证据：contract ENV 下 C++ `ir -O0` 与 pa `.ir` **逐字节相同**；生产默认 -O2 会在源码出现 `isinstance` 时按需开启运行期类型标签（`pa_any_type_is` 调用），pa canonical 只复刻契约口径 → 静默恒 False。`329_type_tags_repr.py`（首差 `None` vs `0`）、`331_type_tags_rc.py`（首差 `(7, 8)` vs `[7, 8]`，case 头显式 `# pyadamas: type-tags`）同族。

### 4.5 P0 全量清单（17 例；严重度与首差）

| # | 用例 | 归因族 | pa rc | 首差（C++ → pa） |
|---|---|---|---|---|
| 1 | 139_class_decorator.py | lowering | 0 | L2 `Box` → `None` |
| 2 | 188_list_inline_buf.py | lowering | 0 | L8 `1 ab` → `1 <指针地址>`（跨次不确定） |
| 3 | 204_list_buf_pool.py | lowering | **139** | L1 有输出 → 空（SIGSEGV） |
| 4 | 263_p3_call_tag.py | lowering | **1** | stdout 相同但 rc 0→1 |
| 5 | 283_simd.py | lowering | 0 | L20 `kind 2.0 2.5 2.0 2.0` → `kind 2 2 2 2` |
| 6 | 329_type_tags_repr.py | contract_mask | 0 | L1 `None` → `0` |
| 7 | 331_type_tags_rc.py | contract_mask | 0 | L3 `(7, 8)` → `[7, 8]` |
| 8 | 487_append_list_rc.py | lowering | **139** | L1 有输出 → 空（SIGSEGV） |
| 9 | 506_file_io.py | lowering | **1** | L7 `with_exc 1` → 空（未捕获异常） |
| 10 | 562_for_rebind_types.py | lowering | **1** | L7 `1.0 2` → `1 2`（跨次不确定） |
| 11 | container_eq_nested_unknown.py | lowering | 0 | L1 `nested-eq True` → `nested-eq False` |
| 12 | deep_nest_destroy.py | lowering | **1** | L7 `link built` → 空 |
| 13 | inline_dict_smoke.py | mixed | **139** | L1 有输出 → 空（SIGSEGV） |
| 14 | isinstance_dynamic.py | contract_mask | 0 | L1 `1 0 0 1` → `0 0 0 0` |
| 15 | isinstance_neg_branch.py | contract_mask | **139** | L1 `int AB` → 空（SIGSEGV） |
| 16 | list_mixed_numeric_eq.py | lowering | **1** | L5 `True 1 0` → `False 0 ` + ValueError |
| 17 | net_udp.py | lowering | **139** | L1 `sent 5` → 空（SIGSEGV） |

**严重度**：SIGSEGV 5、未捕获异常 rc=1 5、静默输出差异 7（其中 2 例输出跨次不确定 = 读未初始化/指针泄漏）。**这 17 例在 C++ 编译器 T5/suite 里全绿**（因为跑的是 C++ 产物），切默认后才会暴露。

### 4.6 R73 回归守卫与基线（11 个最小复现 + 三条判据）

R73 把 §4.1–§4.4 的最小复现、§5 的 -O2 档 3 例，以及同族的装饰器/RC 形态落成 `tests/run/`
**11 个不编号用例**（套件 837 → 848），并加 `tools/p0_guard.py` 做持续检查。用例表与直编实测首差：

| # | 用例 | 对应 P0 | 直编 -O0 | 直编 -O2 |
|---|---|---|---|---|
| 1 | `for_rebind_float_annotation.py` | P0-1 | 静默错值 L1 `1.0`→`1` | 同左 |
| 2 | `nested_list_literal_eq.py` | P0-2 | L1 `nested-eq True`→`False` | 同左 |
| 3 | `mixed_list_nan_identity.py` | P0-3 | L1 `True 1 0`→`False 0 ` + rc 0→1 | 同左 |
| 4 | `isinstance_object_value.py` | P0-4 | L1 `True`→`False` | 同左 |
| 5 | `class_decorator_name.py` | #1（139 族） | L2 `Box`→`None` | 同左 |
| 6 | `type_tags_repr_unknown.py` | #6（329 族） | L1 `None`→`0` | 同左 |
| 7 | `type_tags_rc_object.py` | #7（331 族） | L1 `(7, 8)`→`[7, 8]` | 同左 |
| 8 | `bytes_methods_edge.py` | §5 bytes | **PASS** | L2 `False`→`True` |
| 9 | `float_methods_hex_isinteger.py` | §5 float | **PASS** | L5 `True`→`False` |
| 10 | `nonneg_divmod_small.py` | §5 div/mod | **PASS** | L2 `prop 51`→`prop -13` |
| 11 | `list_self_ref_rc.py` | #3/#8（204/487 族） | rc 139、stdout 空 | 同左 |

`p0_guard.py` 三条判据（`check` 子命令）：

1. **stage0 基线**：`stage0 build -O<N>` 产物 stdout+rc 与用例内嵌 `# --- expect ---` 全等；
2. **wrapper 回退等价**：`tools/pyadamas_selfhost.sh build`（先自举、失败/不等价回退 C++）产物 == stage0；
3. **直编已知错值基线**：seed canonical `.s` + cc(rt.o) 产物 == stage0 为 PASS；与 `KNOWN_DIRECT_BAD`
   基线一致为 KNOWN（盲区未变差）；相等为 FIXED（清单缩小，可更新基线）；既不同也不在基线为 FAIL
   （新 P0 / 行为漂移）。`--opt 2` 覆盖 §5 的 pa -O2 管线。

本树实跑（2026-12-13，分支 `r73-tests-p0`，基线 `58853a2f`；stage0 = 本树 Release 构建，
seed = `tools/selfhost_seed.sh` 由同一 stage0 编 L5；命令见 §7）：

- stage0 `-O0`：**11/11** 与 expect 全等（C++ 基线 PASS；新用例进套件后 **848 ran ok / 0 失败**）。
- wrapper（`-O0`，自动回退）：**11/11** stdout+rc == stage0。回退命中 **6 例**（P0-1/2/3/4 +
  装饰器 + 自环 RC）；bytes/float/divmod 的 3 例在 `-O0` 档直编本来就对、不需要回退；
  2 例 `type-tags` 指令用例**未回退**（KNOWN-NO-FALLBACK，输出 == 直编错值，见负结论 1）。
- wrapper（`-O2`，自动回退，另测）：**11/11** stdout+rc == stage0；回退命中 **9 例**，
  仍余 2 例 `type-tags` 未回退。
- 自举直编：`-O0` 档 **8 例** 命中已知错值基线、3 例（bytes/float/divmod）通过；
  `-O2` 档 **11/11** 命中已知错值基线（含 §5 新增 3 例）。
- checkall 接入：T4 自举改动命中时 `gate_p0_guard`（有 seed 即跑，实测 **4.32s**；无 seed 显式
  `[SKIP] p0-guard`，`CHECKALL_P0_GUARD=1` 现场构建 seed ~45s，之后复用）；T5 自举 lane 一并带上。
  实测（本树，`--merge --light --base 58853a2f`，人为加一个 `selfhost/*.py` 未跟踪文件强制命中 T4）：
  T4 五项 + p0-guard 全 PASS，汇总 `TOTAL 7:25.08`、`结果：全部通过`；无 T4 的同一改动面
  （`--merge --light`）为 T0 only：`suite 848 ran ok / 0 失败`、`TOTAL 1:20.72`、全部通过。

**负结论 1（结构性缺口）**：wrapper 的等价闸在 `TYPE_TAGS=0` 契约 env 下比 asm，**不能覆盖
`# pyadamas: type-tags` 用例级开关的 2 例 contract_mask**：源码没有 `isinstance` 时 stage0
不会按需开标签，pa asm 与 C++ 契约 asm 逐字节相同 → 不触发回退，静默错值照旧。即 §4.4 的
contract_mask 在「回退兜底」上无解，只能修 pa 或让 wrapper 感知用例级开关。

**负结论 2（默认 gate 覆盖不到 -O2 面）**：bytes/float/divmod 3 例在 `-O0` canonical 口径下本来就
通过，只有 pa `--opt-level=2` 管线错；`p0_guard.py check` 默认 `-O0` 抓不到这类回退，必须显式
`--opt 2`（与 §5「pa -O2 是独立正确性面」一致）。

**基线维护**：`python3 tools/p0_guard.py direct --opt <N> --dump-known` 生成 `KNOWN_DIRECT_BAD`
条目；P0 修掉后对应条目打印 FIXED（清单缩小），复核后删条目并更新本节数字；新增/漂移打印 FAIL。

## 5. 附：pa `-O2` 档口径的矩阵变化（`--opt-level=2`，M4 标准调用）

回退链若按 M4 口径给 seed 传 `--opt-level=2`（`tools/selfhost_o2_asm_match.py` 的调用形态），同一套矩阵重跑（`--pa-extra='--opt-level=2'`，本树 15–20s）得到：

| 指标 | canonical 默认 | `--opt-level=2` |
|---|---|---|
| pa canonical 接受 | 425 | **410** |
| pa 可运行（+链接） | 327 | **315** |
| pa 拒绝 | 342 | **357** |
| 接受但链接失败 | 98（97 模块符号 + 1 汇编） | **95**（92 模块符号 + **3 汇编**） |
| stdout+rc 相同 | 310 | **295** |
| P0 | **17** | **20**（15 例共有；204/263 变 fail-closed；新增 5 例） |

新增 5 例均为 **pa -O2 发射/优化语义 bug**（首差）：`190_nonneg_divmod.py` `prop 51`→`prop -13`（非负 div/mod 折叠错号）、`191_rem_strength.py` `places 136`→`places 6148914691236517328`（取余强度削减错）、`float_hex_isinteger_tobytes.py` `True`→`False`、`bytes_isascii_rindex.py` `False`→`True`、`295_intloop_thread.py` `92`→SIGSEGV。另新增 2 例汇编失败（`231_float_dict.py`、`563_float_slot_zero_init.py`）。

结论：**pa -O2 管线是独立的正确性面**，不能假设「IR/asm parity 收敛」就语义正确；默认切换若走 -O2 档，P0 盲区从 2.22% 升到 2.61%（20/767），但另有 2 例从「静默错」变成「可回退的拒绝」。

## 6. 剩余风险与建议

1. **盲区不可回退**：P0 17 例（canonical 默认）/20 例（-O2 档）落在「pa 接受且可运行」路径，自动回退按定义不触发。默认切换前要么修掉、要么显式冻结清单并在发布说明中披露。
2. **接受判据必须含 as/cc**：canonical 接受 ≠ 可运行（98 例，12.78%）。回退驱动必须检查汇编/链接 rc；否则这些用例会产出坏二进制或直接失败。
3. **seed 缺 driver**：97 例仅因 stdlib 模块符号未链接而失败（R71 C9 的 CLI/driver 缺口）。补齐模块编译/缓存/链接驱动后，这 97 例会进入「pa 可运行」集合，**必须同时过行为对拍**——不能只把 accepted 数字做上去（§4 的 17 例就是教训）。
4. **契约口径 ≠ 生产默认**：4 例 contract_mask 证明 M2/M4（contract ENV）数字不能外推默认语义；type-tags 等「按需开启」的默认开关是重点审计面（11 例带用例级开关的 accepted 中 2 例已现错）。
5. **不确定性**：2 例（188/562）跨次运行输出不同（指针/未初始化槽读取）→ 行为对拍要把「重复运行一致性」纳入 P0 复核（`bugs` 子命令已做 3 次重复）。
6. **语料面**：本文只覆盖 `tests/run` 767 例；`tests/modules`、`bench/compare` 12 基准、stdlib 大语料不在矩阵内（R71 的 M4/性能结论另见 162/163）。
7. **回退成本**：seed 冷构建 21.5MB（L5 拼合 24.5s + stage0 -O2 20.9s）；每例失败 pa 尝试 median 25ms。回退本身可接受，但默认切换的启动成本与双二进制发布（162 C12）仍需工程化。

**建议的 R72+ 基线化方式**：每次 master 变更后跑 `matrix`（15–20s）+ `fallback`（~2s）+ `bugs`（~15s），断言：① 回退覆盖数只升不降；② P0 清单只减不增（新增必须归因）；③ 链接失败数只降不升。三条都进 nightly/T5 单列 lane（不阻塞其他 lane）。

## 7. 复现命令

```bash
# 0) 工作树与构建（TMPDIR 必须指到磁盘卷）
git -C /src/luo-proj/pyadamas worktree add /src/luo-proj/.wt/r72-fallback-matrix -b r72-fallback-matrix fdf5cf8d
cd /src/luo-proj/.wt/r72-fallback-matrix
cmake -S . -B build/r72-fallback-matrix -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/r72-fallback-matrix -j8
export TMPDIR=$PWD/build/r72-fallback-matrix/tmp

# 1) seed（自举二进制）= stage0 -O2 编 L5
bash tools/selfhost_seed.sh --stage0 build/r72-fallback-matrix/pyadamas \
    --out build/r72-fallback-matrix/seed --skip-split-check

# 2) 覆盖矩阵 + 行为对拍（767 例，本树 15–20s）
python3 tools/selfhost_fallback_matrix.py matrix --jobs 16 \
    --work build/r72-fallback

# 2b) -O2 档口径（可选，见 §5）
python3 tools/selfhost_fallback_matrix.py matrix --jobs 16 --pa-extra='--opt-level=2' \
    --work build/r72-fallback-opt2

# 3) 回退等价演练（48 拒绝 + 16 链接失败）
python3 tools/selfhost_fallback_matrix.py fallback --work build/r72-fallback \
    --samples 48 --link-samples 16 --jobs 8

# 4) P0 串行复核 + contract 口径归因
python3 tools/selfhost_fallback_matrix.py bugs --work build/r72-fallback

# 5) 与 R71 工具对账（应得 accepted=425 / rejected=340 / stage0_skip=2）
python3 tools/selfhost_corpus_report.py build/r72-fallback-matrix/pyadamas tests/run

# 6) R73：P0 盲区回归守卫（11 个 tests/run 最小复现；需上一步的 stage0 + seed + rt.o）
python3 tools/p0_guard.py check --stage0 build/r72-fallback-matrix/pyadamas     --seed build/r72-fallback-matrix/seed/seed --rt-o build/r72-fallback-matrix/rt.o
python3 tools/p0_guard.py direct --opt 2 --stage0 ... --seed ... --rt-o ...   # -O2 档口径（§5）
python3 tools/p0_guard.py list                                              # 用例/归因/是否可回退
bash tools/checkall.sh --merge --light --base 58853a2f                        # T4 自举 diff 命中时的可选 gate
```

产物（不提交，`.gitignore` 的 `build/` 下）：

- `build/r72-fallback/matrix.json`（767 例逐例记录：状态/耗时/hash/首错/B 桶/对拍结果）、`matrix-summary.txt`、`fallback.json`、`bugs.json`；
- `build/r72-fallback-opt2/matrix.json`（-O2 档口径）；
- 差异证据：`build/r72-fallback/cases/<p0|link_fail>/`（pa.s、两侧 stdout）、`build/r72-fallback/bugs/<case>/`（pa.s/.ir、ref.ir、contract bin、stdout）；
- P0 最小复现脚本：`build/r72-fallback/repro/{p0_a,p0_b,p0_c,p0_d}.py` + `repro_p0.sh`。

## 8. 交付物

- `tools/selfhost_fallback_matrix.py`（新增，~1060 行）：`matrix` / `fallback` / `bugs` / `summary` 四个子命令；只读分析，不构建 stage0、不改 selfhost/、不改编译器行为。
- 本文档：矩阵口径/数字、回退覆盖结论、P0 清单（3 个详细最小复现 + 1 个契约口径类 + 17 例全表）、-O2 档变体、剩余风险。
- 数据：`build/r72-fallback/{matrix,fallback,bugs}.json`（另有 `matrix-summary.txt`）；`build/r72-fallback-opt2/matrix.json`。
- R73 增补：`tests/run/` 的 11 个 P0 最小复现（不编号；含 §4.1–§4.4 的 3 个详细复现 + bytes/float/divmod + 装饰器/RC/type-tags）、`tools/p0_guard.py`（check/direct/wrapper/list/selftest）、checkall `gate_p0_guard`（T4 自举改动命中时的可选 gate；`CHECKALL_P0_GUARD=1` 现场构建 seed）；本节 §4.6 记录 848 ran ok 与两条负结论。
