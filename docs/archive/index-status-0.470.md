# docs/index.md「当前状态」快照（0.470，2026-11-24 口径）

> 本文件是 2026-11-27 文档重整时从 [docs/index.md](../index.md) 轮转出去的「当前状态」一节，
> 正文原样保留，未做修改。当时的版本口径是 CHANGELOG **0.470**（HEAD `8557f7a`，2026-11-24），
> 其中的用例数（469）、difftest 数（440）、超限文件清单（typecheck.cpp 1227 / cdecl_parse.cpp 1271）、
> 向量化覆盖（4 基准/9 循环）、milestone 列表都已被后续版本覆盖，**只作历史对照，不要再引用为现状**。
>
> 当前状态见 [docs/index.md](../index.md) 的「当前状态」一节；逐版本变更见 [CHANGELOG.md](../../CHANGELOG.md)。

## 当前状态

当前状态（对应 CHANGELOG **0.470**，HEAD `8557f7a`）：流水线 `源码 → 词法 → AST → lambda 脱糖 → 类型检查 → IR → x86-64 汇编 → 可执行文件` 已打通。语言面支持标量、字符串、`bytes`、列表/元组/字典/集合、切片读写、闭包/lambda/`*args`/`**kwargs`/装饰器、推导式、生成器表达式（惰性）、`with`、异常值、类（字段/方法/C3 多继承/`super()`/各类装饰器/类名当值）、`match/case`、`del`、复数、f-string 格式说明、dunder 协议、`Generator[Y, S, R]` 标注、`async for` 自定义 `__aiter__`、`open`/`input`/`sys.stdin`、`struct` 值类型与 `cimport`/`cdecl` C 互操作；标准库内置 28+ 模块及封装 OpenBLAS 的 `linalg`。

验证现状（每条命令都能直接复现）：

以下为 **0.470 闸门记录**（口径见 [next-round-plan.md](next-round-plan.md) §0；耗时随机器浮动，不写死）：

| 门 | 命令 | 现状 |
|---|---|---|
| **一键闸门** | `bash tools/checkall.sh --full` | **全部 PASS**（8 项闸门，见 [testing.md](testing.md)） |
| 运行用例 | `PYADAMAS_TEST_JOBS=16 bash tests/run_tests.sh build/gfix build/lead/pyadamas` | **469 ran ok，0 失败**（普通 + ASan 各一遍） |
| 差分对拍 | `flock /tmp/pyadamas-difftest.lock bash tools/difftest.sh build/lead/pyadamas` | **440 个用例，0 个不一致**（0.471 起默认并行 + 首轮不一致自动单路复跑） |
| 体积 | `bash tests/check_size.sh` | **仍失败**：`src/typecheck/typecheck.cpp` 1227、`src/cimport/cdecl_parse.cpp` 1271（>1200） |
| 内存（**默认不跑**） | 见 [semantics-audit-playbook.md §13](semantics-audit-playbook.md) | 仅当改动触及 `runtime/` 内存路径或 lowering 所有权时**定点**跑，且用过滤器 + `JOBS=16` |

性能与能力的 **0.470 口径**见 [nightly-summary.md](nightly-summary.md)：12 个经典基准 × -O0/-O1/-O2 输出 **36/36** 与 CPython 一致
（nbody 109,040,119 条 ≈ −45.31%、spectral_norm 94,637,438 ≈ −61.75%、sieve −8.58%、matmul −4.52%，相对夜间/0.418 基线），
向量化覆盖 **4 个基准 / 9 个循环**（matmul、spectral_norm、nbody、sieve），其余 8 个基准的阻塞点见 [vectorization-coverage.md](vectorization-coverage.md)（这是 0.470 的数字；该文档 §0 的 0.479 收尾口径已是 5/12 命中、7 个 0 触发）。

剩余主要缺口（与 [next-round-plan.md](next-round-plan.md) 对齐）：8 个基准的向量化（masked 向量化 / 嵌套循环 / 调用屏障）、装饰后的 `__iter__`（内建迭代路径不查类属性包装函数）、未初始化变量读取返回 0（需哨兵/数据流分析）、
P4 删特化（spectral_norm 仍约 1.13× 依赖特化）、asyncio 边角、异常对象 traceback/列号/`.debug_info`、字符串码点语义 S3、
`Fraction`/`Decimal` 与 `int` 的混合运算（静态签名不接受，见 [stdlib-gaps.md](stdlib-gaps.md)）；`argparse` 实测可用，`dataclasses` 只能 import、`@dataclass` 不合成 `__init__`（实测）；
check_size 仍有两个超限文件待拆（`typecheck/typecheck.cpp` 1227、`cimport/cdecl_parse.cpp` 1271）；下一阶段任务与验收标准见 [next-round-plan.md](next-round-plan.md)。

历次里程碑（完整版见 [CHANGELOG.md](../CHANGELOG.md)）：0.158–0.171 前端基线 281 → 501 / 596；0.172 修 handler 记录空闲链表；0.173 新增 Windows 目标；0.174–0.197 打通零开销异常 Z1–Z4；另有 GC 根扫描收窄、字符串码点语义（0.186）、间接调用统一 ABI（0.188）；0.198–0.202 完成 **Z5**：表驱动成为默认路径，`_setjmp` 670 → 361（-46%），可挂起函数永久保留 setjmp 是设计上的降级，`--no-zero-cost-exc` 可回退；0.203–0.204 落地寄存器分配 R1–R4（活跃性 + 线性扫描 + caller 池 + 浮点线性扫描），正确性收益明确但性能收益为零；同期恢复四语言经典基准（[结果](../bench/compare/RESULTS-release.md)）：9 用例全部标注、输出与 CPython 逐字节一致（详见 [zero-cost-exceptions.md](zero-cost-exceptions.md)）。0.205–0.209 IR 重构四步（稳定指令/块 ID、use-def 索引、tag 操作数、DCE 改用索引）并记录「暂不上 SSA」的取舍；0.210–0.213 修四个正确性 bug（>6 参数含浮点的间接调用丢实参、堆槽 LICM 外提、RcMark 寄存器化、切片赋值缺类型检查）；0.214 `join(T, None)` 返回 `Optional[T]`（热循环 4.7×）；0.215–0.216 根治两类 unknown 值 use-after-free；0.217–0.218 ASan 成为一等公民并覆盖运行时内部；0.219–0.233 **泄漏从 23 处清到 0**，新增 `rt_diag.c` 诊断模块；0.234–0.242 **RC/GC 性能优化**：GC 零回收退避（容器段 major 8211 → 22）、容器逐元素堆位图、按位置放宽 exact-RC（用例 41 → 50）、按需关闭索引维护（`bench_rc_gen` 0.75x → 0.90x）、Go pacer 公式（GC 次数 34 → 7）、增量清扫（最大停顿 5.09ms → 1.68ms，-67%）、inc/dec 内联（符号调用 239 → 0）、RAII 作用域守卫（`jp_value` 手工 pin 4 → 0）。**性能归因修正**：原写的「`__pa_main` 调用密度过高（42 块 / 106 call）」描述的是 0.204 之前的 matmul，实测顶层调用几乎全是 `call.rt`（用户调用 0–2 个），真障碍是顶层变量为全局、不在只处理 slot 的分配器候选集里——见 [regalloc.md](regalloc.md)。
