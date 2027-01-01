# PyAdamas 全项目并发审计 · 汇总报告（2026-12-30）

> 处置状态见 [00-status.md](00-status.md)（2026-12-31）：各未收口项的状态（OPEN-DECISION / ACCEPTED / LOW-CONFIDENCE / 待复核）与复核后的证据以该文件为准；本报告保持 2026-12-30 原文不变。

## 审计方式

- 20 个只读审计分区并行覆盖：前端、类型检查 + IR、lower（5 区）、优化器（2 区）、后端（3 区）、驱动 + shared、C 运行时（2 区）、stdlib（2 区）、bootstrap 工具链、自举运行时 Python 实现、工具 + 测试设施 + 文档。
- 审计对象为当时工作树（含未提交改动）；未修改任何源码，未运行构建/测试（所有结论来自静态阅读与只读小实验/CPython 对照）。
- 每个分区的完整证据、触发场景、修复建议见同目录 `01-*.md` … `20-*.md`；统一规则见 `BRIEF.md`。

## 发现统计

| 级别 | 数量 |
|---|---|
| P0（静默错值 / 安全漏洞 / 内存破坏） | 3 |
| P1（明确缺陷或高风险隐患） | 20 |
| P2（边界缺陷 / 健壮性 / 测试盲区） | 67 |
| P3（当前不可达或低影响） | 6 |

> 严重度为各分区自评；部分条目（标注“置信度中/低”或“未实际编译复现”）建议先做最小复现再定级。

---

## P0（建议立即处理）

1. **`enumerate(start=...)` / `sum(start=...)` 合法关键字参数被静默忽略，且关键字表达式不被求值** — `src/lower/builtin2.py` / `builtin3.py`（详见 `06-lower-builtins.md`）。错误结果 + 丢失副作用/异常。
2. **`gpromote` 不处理循环内 `return`，提前返回时全局变量更新丢失** — `src/opt/gpromote.py:325-380`（详见 `08-opt-a.md`）。O2 下全局状态静默回退。
3. **tar 解压跟随归档内符号链接，可向解压目录外写文件或改权限** — `stdlib/tarfile.py:926,956,975,989,1004,1184`（详见 `17-stdlib-b.md`）。安全漏洞（Zip-Slip 变体）。

## P1（20 条，按主题）

### 编译器语义 / 静默错值
- **多继承字段偏移错位**：非首要基类含与前缀重名的字段且其后还有本类字段时，布局去重跳过字段但块平移仍按完整下标计算，可读错槽位/越界（`src/lower/inherit.py:430-457,738-822`，标注“中—高，若实测越界应升 P0”；`03-lower-core.md`）。
- **编译后 `re.Pattern.findall` 多捕获组返回错误结构**（实例方法固定走单字符串路径，静态类型也误标 `list[str]`；`src/lower/natcls.py:54,683-688,768-800`；`03-lower-core.md`）。
- **dataclass 字段级 `compare=False` / `repr=False` 被静默丢弃**，合成 `__eq__`/`__repr__` 与 CPython 不一致（`04-lower-expr-op.md`）。
- **`with` 目标赋值抛异常时 `__exit__` 尚未注册**，清理协议被跳过；自定义 `__exit__`/`__aexit__` 收到的是类型名/消息字符串/空 traceback 而非异常对象（`src/lower/` `with_stmt.py` 等；`07-lower-controlflow.md`）。
- **`isinstance(x, T)` 在静态类型可折叠时跳过 `x` 的求值**，吞掉副作用或异常（`src/lower/builtin2.py:138-148`；`06-lower-builtins.md`）。
- **多个内建方法专用 lower 只读位置参数，合法关键字参数被静默忽略**（如 `dict.get(..., default=...)`、`file.seek(..., whence=...)`；`05-lower-call.md`）。
- **未知元素类型的动态 `*args` 后跟位置参数时，`*args` 尾部元素可能被丢弃**（`05-lower-call.md`）。
- **`random.randint()` 命中完整 int64 区间时宽度回绕为 0**，固定返回下界且不消费 RNG（`runtime/selfhost/random_mod.py` 等；`19-runtime-selfhost.md`）。
- **`**dict` 关键字解包调用被类型检查器误报“缺参/意外关键字”**（`*args` 有豁免、`**kwargs` 没有；`src/typecheck/methods.py:873-909,959-1040`；`02-typecheck-ir.md`，合法程序被拒）。

### 运行时 / 并发 / 内存
- **O2 内联 `list[i] = 堆对象` 跳过增量 GC 写屏障**（`src/backend/o2_idx.py:558-655`、`o2_idx_tail.py:28-120`；`11-backend-o2.md`，置信度中高，需 GC 压力回归）。
- **子进程 `run()`/`communicate()` 先写完 stdin 再排空 stdout/stderr，大输入+大输出可永久死锁**（POSIX 与 Windows；`rt_subprocess_posix.c:216-263,553-625`、`rt_subprocess_win.c:433-489,835-889`；`15-runtime-net.md`）。
- **共享 socket 收发缓冲在 close 时直接释放，阻塞中的协程恢复后 UAF 风险**（`rt_net.c:363-371,1143-1267,1454-1462`；`15-runtime-net.md`，置信度中，建议 ASan 压测）。

### stdlib / 安全
- **ZIP/TAR 反斜杠路径清洗在 Windows 上不完整**，目录穿越（`stdlib/zipfile.py:464`、`stdlib/tarfile.py:917,939,1184`）。
- **`urlopen` 未校验请求头/方法 CRLF**，可注入额外 HTTP 头（`stdlib/urllib/request.py:217,272`、`curl_glue.c:74,86`）。
- **`urlretrieve` 使用已删除的 `mktemp` 路径并以普通 `open("wb")` 写入**，TOCTOU/符号链接竞争（`stdlib/urllib/request.py:319`、`stdlib/tempfile.py:164`）。
- **`fnmatch` 在 Windows 未做 `normcase`**，大小写/分隔符匹配与 CPython 不同（`stdlib/fnmatch.py:110`）。
- **`statistics.mode/multimode` 双重循环 O(n²)**（`stdlib/statistics.py:421,439`）。

### 工程 / 工具链
- **Win64 完整运行时已退役，但 CMake / `build.py` / `parallel.py` / `gate.py` / `verify_win64.py` / Windows CI / release 工作流仍依赖 `rt_win64_full.a`**，干净 Windows 与交叉构建链路会失败（`18-bootstrap.md`）。

## P2 主题聚类（共 67 条，完整清单见各分区报告）

- **优化器 / 后端**：LICM 未把 `call.rt.rw_slot` 当槽写（`licm.py:250-270`，显式 pass 链可触发）；lptr 预头无条件 `field.get(base,16)`（低置信，当前主路径大概率不可达）；O2 SysV XMM6–15 未保存/恢复（C 回调 ABI 违背）；Win64 大栈帧缺 `__chkstk`；缺 RHS 的 `index.set` 负下标污染 use-count/活跃位图；`1e999` 使 `f64_bits` 死循环（均需非规范 IR 或特定 C 回调）。
- **前端**：生成器表达式海象未提升（中置信）；`dataclass` 别名导入被误删；`dc=1` 忽略 `init/repr/eq` 等参数；`frozen=True` 在 `dc=0` 被降级；bytes 八进制转义越界不检查；`fb"..."` 非法前缀被接受；EOF 行继续符 `TypeError`；嵌套括号无递归深度保护。
- **类型检查 / IR**：`dict.get/pop/setdefault` 与若干内建返回类型丢失 `None`/默认值/浮点分支；后置注解绕过 int/float 切换检查；`-2^63` 字面量被拒；RC 资源流验证降级为块内检查、`ir_func_check` 未定义计数为死逻辑；类模型 MRO/嵌套 `self` 收集缺口。
- **lower 杂项**：`print(flush=0/None)` 真值、`id(float)`、字典 `KeyError` 丢键值、`subprocess text=False` 仍返回文本、`json.loads` 第二参数语义、`bool+float` 类型通过但 lower 拒绝、静态 float 除零不抛异常、`raise e from cause` cause 丢失、实参求值顺序、duplicate `*` 等。
- **运行时**：CFFI/dylib 路径内嵌 NUL 截断；字典 24 位索引约 1678 万条目后编码冲突（中置信）；`subprocess` POSIX DEVNULL 复用只读 fd；超时不杀进程组；fork+malloc 风险；Windows `FIONBIO`、`socketpair` 端口抢占、`poll` 伪就绪、COMSPEC/argv NUL；有限超时在 vthread 内阻塞整个 M 等 9 条（`15-runtime-net.md`）。
- **stdlib**：`deepcopy` 元组不记忆、`heapq` 带 key O(n²)、`string` 拼接 O(n²)、`Decimal.to_integral_value` 误抛、`Fraction.__float__` 溢出、`DictWriter` 不校验 `extrasaction`、`configparser` 编码、`mkdtemp` 权限、curl 重定向跨协议、`rmtree` 竞态、`WeakSet` 相等语义、gzip CRLF 切分、自举运行时 `int()/float()` 下划线规则、UTF-8 尾部不完整序列 replace、`getrandbits(64)` 丢位等。
- **驱动 / 工具 / 文档**：Windows 参数引用尾随反斜杠；`pyadamas deps --json` 固定占位；十六进制浮点不支持且诊断错位；模块缓存键仅大小+mtime；`--case` 重复误报 `incomplete corpus`；`semantic_diff` 不比 stderr；CTest 用例静默丢失（文档 9/7 vs 实际 8/3）；语料计数过期（288/988 vs 245/944）；多篇文档引用 15 个已删除旧 C runtime 文件；`tests/gc_conservative.sh` 使用被拒的 `-O1`；`p2-review.md:99` 失效链接。

## 已明确排除的疑似问题（避免重复排查）

多继承之外，各分区交叉排除了大量误报，例如：整数 `%` 已是 Python floor 语义；`enumerate/sum` 之外的 `sp_mode` 21 位符号解码正确；`buf[got]='\0'` 不越界；Windows `wcl_arg` 转义基本等价 CPython；`aarch64` 对不支持特性显式 fail-closed；`vcall.static` 寄存器映射正确；`escape/escape_local` 为 fail-closed 字段标量替换；`pa_dict_bump` 内部自管 key RC；`unroll` 边界与分支极性正确；`fwd` 跨块 meet 保守；`b0x1.8p2` 之外的 `00`/`0x_1`/`*args` 后 kw-only 标记等与 CPython 3.13 一致。详见各报告末尾“已排除/备注”节。

## 建议修复顺序

1. 3 条 P0 + `inherit.py` 多继承偏移 + `findall` + `with`/`__exit__` + `isinstance` 吞求值（都是静默错值，且改动面在 lower/opt 核心）。
2. GC 写屏障（`o2_idx`）与子进程死锁、socket 缓冲 UAF（内存/并发高危）。
3. 安全类：tar/zip 路径与符号链接、curl 头注入、`mktemp`、Windows 路径。
4. Win64 构建链路退役清理（决定 Windows 验收是否还能跑通）。
5. 其余 P2 按分区报告逐项清理，并补齐对应的 O0/O2 回归用例；测试基础设施盲区（CTest 数量、semantic_diff stderr、文档计数）一并修正。
