# PyAdamas 第二轮 20 路并发审计 · 汇总（2027-01-01）

- 仓库：`D:\code\py\PyAdamas`，`HEAD = 8aecaa18`，工作树含未提交改动（修复残余 + 未跟踪新用例，见 `BRIEF.md`）。
- 方式：沿用第一轮 20 个分区划分（报告编号 01–20 与第一轮一一对应），每个分区先逐条复核第一轮本分区发现（已修复 / 部分修复 / 仍存在 / 已变化 / 无法确认），允许用本机 CPython（3.13.16 / 3.14.11）写并运行轻量脚本佐证；继续审查 `5d4bc06f..HEAD` 与未提交 diff 改动过的区域找新问题。
- 约束：未修改任何源码/stdlib/测试/配置/构建产物，未运行 cmake/bootstrap/gate/`--merge`/`--release`/编译 `pyadamas`/语料/ASan；仅轻量只读脚本。脚本保存在 `docs/audit/round-2/scripts/<NN>-*/`。
- 第一轮报告（只读保留）：`docs/audit/00-summary.md`、`01-*.md`…`20-*.md`；本轮分区报告：`docs/audit/round-2/01-*.md`…`20-*.md`。
- 审计期间仓库有**外部并发改动**（非本次审计写入）：`bootstrap/runtime_selfhost.py`、`bootstrap/runtime_selfhost_modules.py`、`stdlib/tempfile_glue.c` 被修改，新增 `bootstrap/runtime_selfhost_win64_build.py`、`bootstrap/win64_rt_exports.txt`、`bootstrap/win64_rt_imports.txt`、`runtime/win_shim/posix_compat.c`（时间戳 00:43–01:04，正值审计窗口内）。各分区报告基于其读取时的磁盘内容；18/20 分区的 Win64 结论可能随这批并发改动变化。

## 一、第二轮新发现统计

| 级别 | 数量 | 说明 |
|---|---|---|
| P0 | **0** | 未发现新的静默错值/内存破坏/安全漏洞级 P0 |
| P1 | **3** | 见下 |
| P2 | **28** | 多为修复残余、边界遗漏、文档/工具一致性问题 |
| P3（含观察） | 6 | 12、16×3、03 注释、09 观察等 |

### 新增 P1（3 条）

1. **`enumerate()` 仍先求值 `start`，后求可迭代对象**（违反 CPython 参数求值顺序）— `src/lower/builtin2_a.py`（详见 `06-lower-builtins.md`；同处 P2：`enumerate(x, **{})`/`sum(x, **{})` 空关键字解包被无条件拒绝）。
2. **两个 `Optional[str]/bytes` 变量相等比较缺少 NULL 安全分支**，后端字符串快速路径可能对空槽读取长度/数据（崩溃或错误结果，中置信）— `src/backend/` 与 lower 比较路径（详见 `10-backend-asm.md`；配套 P2：Optional 字符串排序类型检查放行但 lower 硬失败）。
3. **POSIX 子进程裸程序名 PATH 未命中时曾回退 `execve(裸名)`，会执行 cwd/子进程 cwd 同名文件** — 当前**未提交工作树已在 fork 前修复**，但**缺回归测试**（详见 `15-runtime-net.md`）。

### 新增 P2（28 条，按分区）

- **01 前端（3）**：类体推导式海象未被 parser 拒绝且不作作用域提升；递归深度按语法节点阈值 200，约 198 层先触发宿主 `RecursionError` 且 `frontend.py` 未捕获；`dc=1` 下被本地函数遮蔽的 `field` 别名被误当 dataclass 字段，可能删除调用副作用。
- **02 类型/IR（4）**：`nonlocal` 名从作用域删除后首次赋值重建为局部 Var 绕过类型/int-float 检查；`sum` 只看首元素、`pow(2,-1)` 负指数未判 float（CPython 脚本实测）；`**dict` 未传给 `check_method_default_use` 导致窄条件误拒；嵌套函数形参遮蔽 `self` 时属性写过度收集。
- **03 lower 核心（1）**：多继承“次级基类新字段”文档自相矛盾、dataclass/findall 支持面文档滞后（另有低置信 `InitVar` 未建模 → `__post_init__` 合成调用不传值，及 1 条 P3 注释过时）。
- **04 lower 表达式（1）**：`to_bytes`/`from_bytes` 把名为 `big`/`little` 的变量当端序常量，不读运行值（脚本语义确认）。
- **05 lower 调用（2）**：未知元素动态序列展开到具体元素类型 `*args` 时尾切片后整体转换失败；旧 indirect 回退在 `*args`+kw-only 默认参数下 ABI 顺序/类型索引风险（低-中置信）。
- **06 lower 内建（1）**：`enumerate(x, **{})`/`sum(x, **{})` 空关键字解包被拒绝（除上面的 P1）。
- **07 lower 控制流（2）**：unknown 接收者动态下标写入在 `big→int` 转换后可能泄漏堆键引用并截断大整数键；rich 异常 `raise ... from cause` 已 fail-closed 但兼容性文档仍称支持。
- **10 后端汇编（1）**：Optional 字符串排序被类型检查放行、lower 只接受精确 `str/bytes`、未窄化时硬失败。
- **11 后端 O2（1，低置信/跨分区）**：静态对象字段与已知全局堆引用写入缺少与 list/dict 一致的显式增量 GC 插入屏障（有精确根/临时 RC/删除屏障等缓解，未做 GC 压测）。
- **13 驱动共享（1）**：`PYADAMAS_WIN64_AS` 为空且编译器为绝对路径时，`assembler()` 把 ` -c` 一并包进引号导致汇编命令失败（中低置信）。
- **15 运行时网络（2）**：父进程 `getcwd()` 失败时即使 PATH 全为绝对目录也整体误报 ENOENT；缓冲发送致命错误异常展开时调用方 `NetSbuf` 引用可能泄漏。
- **17 stdlib B（2）**：归档盘符清洗/`C:` 链接判断未按平台区分，POSIX 上会错误改写合法 `C:` 文件名/符号链接；`urlretrieve` 写入异常时未显式关闭输出文件。
- **18 bootstrap（1）**：旧 Win64 归档缺来源/哈希绑定，增量或 `--no-build` gate 可能把旧 `rt_win64_full.a` 当作当前运行时证据。
- **19 自举运行时（2）**：完整 int64 区间带步长 `randrange()` 有符号减法回绕使步数算成 0（恒返回下界、不消费 RNG；文档承诺 int64 步长时可升 P1）；Linux/glibc 下 `float("nan(payload)")` 可能被 `strtod` 接受而 CPython 拒绝（低置信，需 Linux 目标确认）。
- **20 工具文档（4）**：Win64 退役后仍有可执行文档命令指向 `pyadamas_rt_win64`/`rt_win64_full.a`；未跟踪新回归 `to_bytes_keyword_order.py` 使磁盘语料 1013/1023 却未入 `REQUIRED`；`frontier-assessment.md` 自托管模块数 47 与当前 51 不一致；`tests/check_imports.sh` 循环导入断言放宽到 rc≤2 且不校验诊断文本。

## 二、第一轮发现复核统计（109 条正式条目）

| 状态 | 数量 | 占比 |
|---|---|---|
| 已修复 | **43** | 39.4% |
| 部分修复 | **33** | 30.3% |
| 仍存在 | **20** | 18.3% |
| 已变化（行为改变/问题转移/改为 fail-closed 或文档化契约） | **8** | 7.3% |
| 无法确认（需构建/运行/ASan） | **5** | 4.6% |

> 计数口径：各分区报告复核表中的正式条目（含第一轮 P0/P1/P2/P3；不含仅在“备注/待验证线索”中出现的附加观察）。按分区分布见下表；P2 的 67 条在部分分区按主题归并但仍逐条列出。另有 12 条第一轮备注（12 分区 5 条、15 分区 5 条低置信观察、09 分区 L1–L5 等）在正文中单独复核。

### 分区复核一览

| 分区 | 复核条目 | 已修复 | 部分修复 | 仍存在 | 已变化 | 无法确认 | 新发现（P1/P2/P3） |
|---|---|---|---|---|---|---|---|
| 01 前端 | 10 | 3 | 6 | 1 | 0 | 0 | 0 / 3 / 0 |
| 02 类型与 IR | 6 | 2 | 4 | 0 | 0 | 0 | 0 / 4 / 0 |
| 03 lower 核心 | 3 | 0 | 2 | 0 | 1 | 0 | 0 / 1 / 1 |
| 04 lower 表达式 | 4 | 2 | 0 | 1 | 1 | 0 | 0 / 1 / 0 |
| 05 lower 调用 | 4 | 0 | 1 | 1 | 2 | 0 | 0 / 2 / 0 |
| 06 lower 内建 | 7 | 1 | 2 | 3 | 1 | 0 | 1 / 1 / 0 |
| 07 lower 控制流 | 3 | 0 | 2 | 0 | 1 | 0 | 0 / 2 / 0 |
| 08 优化器 A | 4 | 4 | 0 | 0 | 0 | 0 | 0 / 0 / 0 |
| 09 优化器 B | 6 | 1 | 2 | 0 | 0 | 3 | 0 / 0 / 1 |
| 10 后端汇编 | 2 | 1 | 1 | 0 | 0 | 0 | 1 / 1 / 0 |
| 11 后端 O2 | 6 | 1 | 1 | 2 | 0 | 2 | 0 / 1 / 0 |
| 12 后端基础 | 3 | 1 | 0 | 2 | 0 | 0 | 0 / 0 / 1 |
| 13 驱动共享 | 4 | 0 | 1 | 2 | 1 | 0 | 0 / 1 / 0 |
| 14 运行时核心 | 2 | 2 | 0 | 0 | 0 | 0 | 0 / 0 / 0 |
| 15 运行时网络 | 11 | 5 | 3 | 3 | 0 | 0 | 1 / 2 / 0 |
| 16 stdlib A | 13 | 9 | 2 | 2 | 0 | 0 | 0 / 0 / 3 |
| 17 stdlib B | 9 | 6 | 2 | 1 | 0 | 0 | 0 / 2 / 0 |
| 18 bootstrap | 3 | 1 | 0 | 2 | 0 | 0 | 0 / 1 / 0 |
| 19 自举运行时 | 4 | 2 | 1 | 0 | 1 | 0 | 0 / 2 / 0 |
| 20 工具文档 | 5 | 2 | 3 | 0 | 0 | 0 | 0 / 4 / 0 |
| **合计** | **109** | **43** | **33** | **20** | **8** | **5** | **3 / 28 / 6** |

### 第一轮 P0（3 条）

- P0-1 `enumerate/sum(start=)`：**部分修复**（关键字绑定/报错已补，`enumerate` 求值顺序仍错 → 新 P1；`**{}` 拒绝 → 新 P2）。
- P0-2 `gpromote` 循环内 `return`：**已修复**（逃逸终结符拒绝 + 唯一出口写回 + 回归用例；未端到端编译）。
- P0-3 tar 符号链接逃逸：**部分修复**（主向量与越界链接目标已拒绝，check-then-use TOCTOU 已文档化接受）。

### 第一轮 P1（19 条）现状（以各分区第二轮复核表为准）

> 说明：第一轮 `00-summary.md` 宣称“P1 20 条”，但按分区报告实际只有 19 个 P1 标题（`docs/audit/21-round2-fixes.md` 已指出该计数口径问题）。

- **已修复（10）**：P1-06 `isinstance` 求值；P1-09 `random.randint` 全区间；P1-10 `**dict` 解包误报；P1-11 O2 list 下标 GC 写屏障（静态）；P1-12 子进程 stdin/输出死锁；P1-13 socket 缓冲 UAF（引用计数）；P1-15 `urlopen` CRLF（Python 层）；P1-16 `urlretrieve` 改 `mkstemp`；P1-17 `fnmatch` Windows normcase；P1-18 `statistics.mode` 线性化。
- **部分修复（5）**：P1-02 `findall` 多捕获组（仅静态可追踪模式；动态模式已文档化限制）；P1-04 `with` 目标（复杂目标 fail-closed；简单名动态转换窄残留）；P1-05 自定义 `__exit__`/`__aexit__` 真实异常（仅 `language_gaps` 门控 + 动态/rich 参数；`async with`、traceback、静态普通异常注解仍缺）；P1-08 动态 `*args` 尾元素（长序列已补；未知元素短序列后接显式位置参数仍可能越界/错位）；P1-14 ZIP/TAR 反斜杠/盘符穿越（Windows 盘符相对 `C:evil` 当前工作树已补修，POSIX 过度归一化 → 新 P2）。
- **已变化（3）**：P1-01 多继承字段冲突改为编译期 fail-closed（`unsup`）；P1-03 dataclass `compare/repr` 改为编译期拒绝（未写入兼容性表，文档缺口）；P1-07 内建方法专用 lower 忽略关键字改为 fail-closed（建议降 P2，合法关键字仍未实现）。
- **仍存在（1）**：**P1-19 Win64 完整运行时退役链路**（详见 18/20 分区；新发现 P2：旧归档缺来源/哈希绑定）。
- **无法确认**：0。

### 仍存在或部分修复中的关键残余（按性质）

1. **Win64 完整运行时链路（仍存在，P1）**：CMake 只有 `pyadamas_rt_win_min`，但 `bootstrap/build.py`、`parallel.py`、`gate.py`（`--win64` 目标 `pyadamas_rt_win64` 与 `rt_win64_full.a` 哈希）、`verify_win64.py`、`.github/workflows/{selfhost,release}.yml`、`bootstrap/README.md`、`tools/{compile_suite,win_smoke,win_corpus,multilang_bench,table_suite}.py` 仍硬依赖旧完整归档；本机旧 `.a` 与旧 `gate-*.json` 早于当前编译器，不能作为当前证据。新 P2：旧归档缺来源/哈希绑定。
2. **`__exit__` 协议（部分修复）**：真实异常类/值仅在 `language_gaps=1` 且参数无注解/unknown/object/Any/rich 异常类时生效；默认启发式、`async with`、traceback、静态普通异常注解仍走字符串/None 简化 ABI（`docs/reference/compatibility.md:37` 已部分记录）。简单名 `with` 目标在 handler 注册前的动态类型转换仍可能抛异常（窄 P2）。
3. **`re.Pattern.findall` 多捕获组（部分修复）**：字面量/可追踪局部模式且组数≥2 走 `pa_re_findall_groups_str`；动态/不可追踪模式 `ng=-1` 仍为单字符串（`compatibility.md:74` 已声明）。
4. **`*args` 短动态序列 + 显式后续位置参数（部分修复）**：`call2.py:818-856` 等仍可能提前越界或错位；长序列尾部已补。
5. **lptr preheader 推测读 `field.get(base,16)`（部分修复/低置信）**：类型门已排除 `|`/`None` 联合容器，但无非空/支配证明，非规范 `Optional[...]` 或运行时 null 残余未彻底证伪。
6. **O2 SysV XMM8–XMM15 未保存恢复（仍存在，中置信）**：C→编译回调 ABI 违背未端到端复现。
7. **stdlib 的已文档化或小边界**：`KeyError` 键值、`subprocess` 字节流、`json.loads(sample)`、`float / 0` IEEE 语义、`configparser.read_dict(None)→""`、`bisect` `hi=-1`、`rmtree` TOCTOU、`copy.deepcopy` frozenset/回指元组残余、`configparser` Windows ANSI 代码页不覆盖、`frozen=True` 不强制。
8. **工具/文档**：`semantic_diff` 不比 stderr；`deps --json` 固定占位；模块缓存戳记缺二进制哈希；CTest 文档 `tools/README.md:122` 仍写 Win64 7 项；语料未跟踪新用例导致 1013/1023 与 1012/1022 漂移；约 54 处旧 `runtime/rt_*.c` 引用仍在；`enumerate/sum **{}` 等。

## 三、仍存疑 / 需构建或运行才能确认（汇总）

- 所有语义“已修复/部分修复”结论均为静态核实或 CPython 对照，**未运行 PyAdamas 编译产物**：尤其 `gpromote`、`with`、`enumerate`、Optional 字符串比较、O2 写屏障与 XMM、lptr、inline EH、Win64 栈探测/结构体副本、`random`/`Fraction` 运行时浮点行为。
- 需 ASan/GC 压测：O2 写屏障回退（增量标记相位）、静态字段/全局堆写屏障缺口（11 分区 P2 候选）、socket fd 复用竞争、inline 异常路径 RC/finally 清理。
- 需 Linux 目标/实机：glibc `float("nan(payload)")` 接受性（19 分区 P2 低置信）；Win64 大栈帧 SEH 极值路径；`check_imports.sh` rc≤2 误报面。
- 需构建/运行确认的跨分区线索：`InitVar` 是否被类型层放行；`nonlocal` 删除重建是否被 lower 修复；`ir_func_check` 新 undef 判定在既有 `tools/selfhost_*_check.py` 上的行为；`py_matrix`/cache 戳记碰撞。

## 四、第二轮值得优先处理的条目（建议）

1. `enumerate(start=)` 求值顺序（P1，易修）与 `enumerate/sum` 空 `**{}`（P2）。
2. 两个 `Optional[str]` 相等比较的 NULL 安全分支（P1，中置信）——补最小复现并核对 `pa_str_eq` 空指针策略。
3. 为 POSIX PATH 未命中拒绝路径补回归测试（当前工作树已修，P1）。
4. Win64 完整运行时链路的最终决策落地（恢复或正式降级 `--win64` 并参数化所有引用），同时给旧归档加哈希/来源校验。
5. 为 `with` 门控 ABI、`findall` 动态模式、`*args` 短序列、lptr 等残余补回归用例与文档；清理 `tools/README.md:122`、语料计数、旧 `runtime/rt_*.c` 引用、`check_imports.sh` 弱断言。
6. 对第 11 分区跨文件 GC 屏障候选做 GC 压力/ASan 验证，对 SysV XMM 保存补 C 回调最小复现。

> 详细证据、脚本与触发场景见 `docs/audit/round-2/01-*.md` … `20-*.md`；脚本在 `docs/audit/round-2/scripts/`。
