> **2026-12-06 状态块（0.950 树）**：M4 NaN-boxing 完成「基础设施 + int-tag 实验模式」两个里程碑——
> 编解码原语、unknown 域全堆指针/真 big 打 tag、tag 通道与 int-tag 共存、边界行内化均已落地，
> **int-tag 实验套件与默认路径完全对齐（640/7）**；但 int-tag 性能仍净负（Any 密集 +2%~+77%），
> 因此**维持 opt-in**，默认表示不变。float-raw 尝试被「静态容器（`list[int]`）零拷贝重解释为
> `list[unknown]` 时元素是裸 int64」阻塞，已回退，前置条件是先定容器重解释的元素编码语义。
> 详见 [nan-boxing-design.md](nan-boxing-design.md) §8。其余工作线不变：unknown 收敛（主线）、
> GC 并发阶段 2（默认关）、RC 头 32B（已收口）。

# 当前轮路线图（0.72x 起）

> 基线：**0.950（2026-12-06，代码基线 `7fa43dc` = 0.949）**。本页取代
> [archive/round-0.471-0.518.md](archive/round-0.471-0.518.md)（0.471–0.518 的旧计划；其 P0/P1/P2/P3
> 与并行分工已全部结账，完成/判负概览见归档文件头）。
> 与 [roadmap.md](roadmap.md)（阶段记录 + 技术债）分工不同：**这里只排现在做什么、按什么顺序、怎么算做完**。
> 时点快照看 [HANDOFF.md](HANDOFF.md)。
>
> 数字口径：`[实测]` = 2026-11-27 在本仓库跑出来的（命令与耗时见 §0）；`[记录]` = CHANGELOG
> 或设计文档的既有记录；`[待复测]` = 还没在当前 HEAD 取证。**不写没跑过的数字**。

## 0. 基线

| 项 | 值 |
|---|---|
| HEAD | 0.950（2026-12-06，文档整理提交；代码基线 `7fa43dc` = 0.949 阶段 3a-2）[实测] |
| 版本 | CHANGELOG 顶格 **0.950**；`build/lead/pyadamas deps --json` 实测 `compiler.version=0.950`、`module_abi=2`。0.724/0.725 是两次文档/量测提交，已在 CHANGELOG 0.726 条目里说明[实测/记录] |
| 本轮闸门 | `bash tools/checkall.sh --quick --jobs 8`（2026-12-06，0.950 树）**全部 PASS**：增量构建 0.09s、suite **199 ran ok / 0 失败**（43.88s，quick 子集）、difftest **137 个用例 / 0 不一致**（19.00s，quick 子集）、check_size 通过（5.23s）、win64_target 通过（7.78s，含 Wine 实跑 12 例）、avx512_vect 通过（1.20s）、mn_skeleton 通过（4.26s，M=3 线程数/输出）、TOTAL 1:21.44 [实测]。全量套件另测 **640 ran ok / 7 个既有失败**（361/363/364/487/488/503/521；见 CHANGELOG 0.931 起的固定口径）。`--full` 的 8 道闸门（含 12 基准×3 档输出、向量化自检、perf 基线）本轮未跑，口径见 [testing.md](testing.md) |
| ctest | 12 项，11 通过：新增 `pyadamas_gc_strategy` / `pyadamas_nanbox`；`pyadamas_suite` 走全量口径、因 7 个既有失败判红（`checkall --quick` 用 `tests/gate/quick.list` 子集全 PASS）[实测，2026-12-06] |
| 用例规模 | `tests/run` 585、`tests/fail` 107、`tests/*.py` 13、`tests/strict` 19、`tests/unsupported` 1、`tests/modules` 57 个目录 [实测 ls 计数，2026-12-06]。**注意**：suite 640 是 `run_tests.sh` 自身口径（run + modules + cdecl/cfi/module-map 等），与单独 `ls` 的 585/107 不是同一口径，不要混用 |
| 前端基线 | `bash tools/frontend_baseline.sh`（CPython 3.14 标准库 626 个 `.py`，2026-12-06）：syntax **626/626**、default **505/626**、old **507/626**、imports **173/626** [实测]。文件数与 CPython 版本会变，引用必须带脚本 + 日期/版本 |
| 对象/帧布局 | RC 头 **32B**（0.695；`rc:u32` + 永生哨兵 `0x80000000`，负载指针在头之后）；`str` 负载 40B、`list` 48B、`range` 32B；生成器帧头 `kGenHeader=10`（槽从 `8*(10+s)` 起）；函数入口与循环头 `.p2align 5`（32 字节；旧的 16 字节口径已作废）[记录] |
| 实验开关 | VECT 默认开（12 基准 5 命中：matmul −86.5%、spectral_norm −59.6%、sieve −51.9%、nbody −45.2%、mandelbrot −36.3%）；`LOOP_OPT=3` 默认；TYPE_TAGS 按需自动开（源码出现 `isinstance` 就开）；`BORROW_OPT` / `RA_OPT` / `VECT_FASTFLOAT` opt-in；`PYADAMAS_GC_INCR_MARK` / `PYADAMAS_GC_BARRIER` / `PYADAMAS_GC_THREAD` opt-in（默认关）；`RA_SPLIT` / `RA_GRAPH` / `SIMD` 已删（残留 rc=2 报错文案）[记录] |
| CHANGELOG 断档 | 0.559–0.632 在 2026-11-26 的文件回退中丢失，只留 `git log --oneline 0.559..0.632` 与 [refactor-plan.md](refactor-plan.md) [记录] |

**当前三条工作线**（摘自 CHANGELOG 0.7xx 与 [unknown-convergence.md](unknown-convergence.md)）：

1. **unknown 收敛（当前主线，§1）**：瓶颈是「泛型函数 + 分别编译」；`heapq` 的 `nlargest`/`nsmallest`/`merge`
   是 container 基准 14/18 unknown append 的来源；0.719–0.722 局部推断修法全部回退，0.725 实测模块内调用点填洞也不生效。
2. **GC 并发 B 路线阶段 2（次主线，§2.1–2.2）**：后台标记线程可运行、正确、20/20 稳定，但比同步标记慢约 24%，默认关。
3. **RC 头 32B（已收口，§2.3）**：0.695 落地，gcbench RSS 41.7 → 34.8 MB（−16.6%）。

## 1. 当前主线：unknown 收敛（泛型 + 分别编译）

**结论**（[unknown-convergence.md](unknown-convergence.md) §1、§6）：unknown 的主要代价不来自「局部变量推不出来」，
而来自「泛型函数 + 分别编译」。实测 container 基准的 14/18 unknown 元素 append 全部来自 `stdlib/heapq.py` 的泛型函数
（`nlargest`/`nsmallest`/`merge`：裸 `list` 形参 → 元素类型是洞；分别编译下调用点填的是接口副本，改不到已编译的函数体）。
0.719–0.722 的三次局部推断修法全部回退（套件分别 600/602、600/602、598/602，静默错值），0.723 否定「`Symbol::ty` /
`read_ty` 分离」的前提；**0.725 又实测出：连模块内调用点填洞都没有反映到函数体**（§8）。

唯一值得做的方向：**让泛型函数在分别编译下拿到实参类型**（§6）。分三步，每步独立可回退：

| # | 任务 | 验收 | 来源 / 风险 |
|---|---|---|---|
| 1.1 | **先查「模块内填洞为什么没生效」**（三步排查，都是小改动、可单点验证）：① `xs: list` 解析出的 `p.ty` 到底是 `fresh_hole` 还是 `t_unknown()`——两者混淆时 `ty_contains_hole` 判假，`fill_holes_recursive` 不会被调用；② 即使填了 `p.ty`、置了 `sig_dirty`，worklist 重查 `funcdef_impl` 时是否重新声明了形参作用域；③ 重查后 `cur_->vars[xs]` 是否已是 `list[int]`（加一行调试打印即可确认） | 用 §8 的最小复现（见下）跑 `PYADAMAS_TYPE_STATS=1`，先确认 `f.x`/`f.ks` 当前确实出现在 `local_unknown`/`container_elem` 统计里；只做排查、不改行为，套件 603 + difftest 546-0 保持全绿 | [unknown-convergence.md](unknown-convergence.md) §8 三个排查入口；第 1 步确认前**不要动跨模块接口** |
| 1.2 | **模块内接线**：按 1.1 的定位修「调用点填洞 → `sig_dirty` → 函数体重查」这条链路（机制已存在：`src/typecheck/call.cpp:229` 的 `fill_holes_recursive` + worklist，但实测不生效） | 最小复现的 `f.x`/`f.ks` 从 stats 中消失（或至少元素类型不再是洞）；container 基准的 unknown 元素 append 开始下降；套件 603 + difftest 546-0 | 同上；这是推断放宽，错判会静默错值——difftest + 套件是唯一防线，先小步、可独立回退 |
| 1.3 | **跨模块收敛（独立一版）**：接口里携带「形参洞是否已被调用点填充」的信息，编译顺序上双方都能收敛；需 bump `kModuleAbiVersion`（当前 `deps --json` 实测 `module_abi=2`，bump 后旧 modcache 才会失效） | 验收线（§6.3）：**container 的 unknown 元素 append 从 14 降到个位数**；套件 603 + difftest 546-0 全绿；旧 modcache 必须判失效 | [unknown-convergence.md](unknown-convergence.md) §6.1–6.3；⚠️ 改接口格式是独立版本的量，不与 1.2 同批 |

最小复现与当前实测（§8，逐字口径）：

```python
def f(xs: list) -> int:        # 裸 list -> 元素是洞
    ks: list = []
    for x in xs:               # x 仍是 unknown
        ks.append(x)
    return len(ks)

def main() -> int:
    data: list[int] = [1, 2, 3]
    return f(data)             # 实参 list[int]，洞应被填成 int
```

`PYADAMAS_TYPE_STATS=1` 结果：`cat=container_elem count=2 examples=f.out,f.ks`、
`cat=local_unknown count=2 examples=f.y,f.x`——**连模块内的调用点填洞都没有反映到函数体**。

不要再试（已证伪，理由见文档）：

- 修局部变量推断本身（0.719–0.722）：套件三次都掉到 598–600/602，静默错值（[unknown-convergence.md](unknown-convergence.md) §5）；
- `Symbol::ty` / `read_ty` 分离（0.723）：前提被反汇编数据否定（interp2 的 `local_unknown` 只带来 1/49 的未知元素 append，是非问题）；
- 调 pacer 改善并发 GC 的 24% 回退（0.723）：与保守扫描/跨核冷访问无因果。

## 2. 次主线：GC 并发（阶段 2）与 RC 头 32B

### 2.1 现状与决策：阶段 2 默认关

三层状态的准确说法（[concurrent-cycle-gc-design.md](concurrent-cycle-gc-design.md)「现状实测」那节的 §8.2）：

| 机制 | 现状 | 是否并发 |
|---|---|---|
| 清扫分片（`GC_SWEEP_BUDGET`） | 已实现，分配点推进 | ❌ 与 mutator 同线程，只是**分片**不是**并发** |
| 标记分片（`PYADAMAS_GC_INCR_MARK=1`） | 已实现并验收（0.700） | ❌ 同线程，**增量**不是**并发**；吞吐 −32%~−52% |
| 后台标记线程（阶段 2，`PYADAMAS_GC_THREAD=1`） | 已实现（0.705–0.711） | ✅ 真并发；20/20 次收集无崩溃，但**比同步标记慢约 24%**，默认关 |

**决策：保持默认关（opt-in）**。24% 来自保守扫描与两核冷访问（标记表查表 + 两核各自 cache miss），
不是原子操作/false sharing；Go 每个槽都有精确类型、我们的 unknown 域是保守扫描——这是设计差异，不是可优化掉的浪费（§9.4）。
默认路径仍是同步标记 + 增量清扫（安全 fallback）。

### 2.2 重启顺序（§9.5）

1. 先量**保守扫描次数 / 标记对象总数**（§9.4 的量化前提）；
2. pacer 改进（控制标记推进速率，不只控制触发时机）——⚠️ 0.723 的补充判断：pacer 与 24% 无因果，
   调它不改变这些 cache miss，所以这步必须在第 1 步量化之后重新评估，**不能当既定收益**；
3. 线程常驻 + 条件变量（实测只值 0.76ms，但结构更干净）。

不要再尝试（已判负）：

- **标记位搬出对象头**（0.710 按符号归因：cache miss 分散在 libc free、标记表查找、扫描三处，不在标记位那里）；
- **给保守路径加「先读对象头」的头部快路径**（0.711：19 个用例失败、3 个段错误——保守扫描收到的可能是任意机器字，读头即读野指针）。

立项口径（§8.5）：收益只对 **GC 重负载/大堆场景** 可测（`13_gc`、`174_gc_construct_roots`、大堆 churn、10k VT），
**不能用 12 个热基准讲故事**；测量用 abbench 15 轮（停顿下降可测、吞吐回归 <2% 噪声级）；同步标记基线始终保留为 fallback。

### 2.3 RC 头 32B：已收口

- **现状** [记录]：RC 头 32 字节（0.695）：`next`/`prev` 16B + `rc:u32`（永生哨兵 `0x80000000`）
  + `size:u32` + `kind:u8` + `marked:u8`（6 个 GC 标志位）+ `pad:u16` + `young_idx:u32`；负载指针在头之后，
  不再有 64 字节头。gcbench RSS 41.7 MB → 34.8 MB（−16.6%），12 基准 instructions warn=0/fail=0。
- **后续待办：无**。`pad:u16` 不要再用来做标记/集合下标快路径（0.711 判负）；48B 头不再评估（32B 已落地、
  阶段①收益已拿到，[mem-rc-header.md](mem-rc-header.md) 的 48 字节评估属历史口径）。
- **纪律**：再动头布局必须读每处「输出 raw offset」的代码，不能靠 grep `vt - 8` 之类模式（0.693/0.695 的教训）。

## 3. 能力面剩余（旧 P2 结转）

旧 P2 的 3.1–3.13 到 0.518 基本结账（完成/判负见归档文件头）；仍开放或需要交接的只有下面几项（含 3.6 留下的 P0-b 尾巴）。
**都不是当前主线**：只有 §1/§2 清空后才排期。

| 项 | 状态 | 说明 / 接手口径 | 来源 |
|---|---|---|---|
| **包管理 P0-b** | **开放，但用户明确排除本阶段** | P0-a 已落地（0.473）。剩余四条：版本进 mangling + 接口记包坐标（需一次 ABI bump，会改符号/汇编）、`check --imports` 接包映射、本地模块与包同名报冲突、provider 侧 `modules` 声明。按 [AGENTS.md](../AGENTS.md) §0，包管理与 pya-lsp 一律放到最后 | [package-management-design.md](package-management-design.md) 附录「落地记录（P0-a）」与偏差表；[nightly-2026-11-25.md](nightly-2026-11-25.md) §5 |
| **前端基线维护** | 开放（持续项） | 每轮前端/类型检查改动后跑 `bash tools/frontend_baseline.sh`，四口径数字必须带「脚本 + 日期/CPython 版本」；当前 [实测] 626 个 `.py`：syntax 626/626、default 507/626、old 509/626、imports 173/626。目标：按失败簇修 top-3，**不要只刷数字** | [frontend-gaps.md](frontend-gaps.md)（失败簇 top-10、修法清单与状态）、[compatibility.md](compatibility.md) |
| **stdlib 缺口** | 开放、按需 | 旧账两本：51 模块矩阵（0.350 口径：34 可用 / 17 缺失，[stdlib-gaps.md](stdlib-gaps.md)）；原生模块成员 0.517 口径剩 85 项（0.518 还有 fd/系统对象/sys 常量三块在途，之后未重新汇总，[frontend-gaps.md](frontend-gaps.md) §8.5）。**两本都是旧口径，立项前先重测**；多数缺口要新运行期面，纯 stdlib 补不了 | 同上 |
| **asyncio 边角** | 开放、低优先 | asyncio 是原生 C 实现；支持面见 [language.md](language.md) 的 asyncio 一节，边界见 [compatibility.md](compatibility.md)「协程 / Task / Future」行。两处口径不完全一致，**立项前先做一次对账再看缺口清单**（不要直接照抄旧页的「边角」说法） | [language.md](language.md)、[compatibility.md](compatibility.md) |
| **异常 traceback** | 行号已修；其余是**明确边界，不是待办** | 0.494 修了未捕获回溯的抛出点行号（ctest `pyadamas_traceback_lines`）。剩余列号、`__traceback__` 对象、逻辑帧链，均在 [compatibility.md](compatibility.md) 的「异常对象 traceback / 列号」一节记为「不修/延后」并给了原因（帧数=物理栈，-O2 内联后只剩一帧）。除非用户要求，不立项 | [compatibility.md](compatibility.md)（异常对象 traceback / 列号）、[lang-gaps-landing.md](lang-gaps-landing.md) 块3 已知边界 |
| **字符串码点语义 S3** | 开放 | S1+S2 已实现（0.185），S3 未做；缺口清单（`re` 的码点步进/下标换算、格式化宽度、文件 I/O 单位、非 ASCII 大小写与类别）见 [str-codepoints.md](str-codepoints.md) §8.2。⚠️ 该文写作于 0.38x，对象布局/行号引用前以 [runtime.md](runtime.md) 为准 | [str-codepoints.md](str-codepoints.md) §4.3、§8.2 |
| **增量重编** | **已闭环（0.478 完成 1–3）** | 整程序产物缓存 + `run` 复用 + 缓存键确定性均已落地；第 4 项（内嵌汇编器/链接器）明确不做（见 §4）。不是待办 | 归档 §8.1、[compile-speed.md](compile-speed.md) |
| **编译器侧候选**（泛型体按元素类型特化 / 循环内字符串 builder） | **未立项**（先取证再立项） | 证据（heapq 62.7 → 18.3 ms、textwrap 968.7 → 547.2 ms）与立项门槛逐字保留在[归档 §8.3](archive/round-0.471-0.518.md#83-编译器侧候选由标准库轮提出先取证再立项)。两者都要求「≥2 个真实 stdlib 模块各 ≥20% / 只对可证明无别名的循环生效，fail-closed」，否则不做 | 归档 §8.3 |

另：**多继承 vtable thunk 的守卫按 (class, base) 分组**是已知的小性能项（只影响多继承代码，
[nightly-2026-11-25.md](nightly-2026-11-25.md) §5），不是能力缺口，未排期。

## 4. 明确不做

### 4.1 沿用旧页结论（不要立项）

| 方向 | 文档 |
|---|---|
| SSA 化 / 槽位 SSA | [ir.md](ir.md)、[regalloc.md](regalloc.md) |
| 图着色分配 / LiveInterval 第三层 / 块级分裂 | [regalloc.md](regalloc.md)、[regalloc-architecture.md](regalloc-architecture.md) |
| 堆槽提升、IVSR、批量 dec 永生范围检查、dict 末次查找缓存 | [heap-slot-promotion.md](heap-slot-promotion.md)、[ivsr-negative-result.md](ivsr-negative-result.md) |
| 范围版本化边界消除（克隆阶段回退） | [bounds-elimination-attempt.md](bounds-elimination-attempt.md) |
| cpybridge 产品化（协议完备 / IPC 性能 / 关键字参数） | 只作**逃生口**：`from python import …` 仅用于迫不得已的场景，不投产品化；限制写进 [cpybridge-design.md](cpybridge-design.md)（2026-11-24 定） |

### 4.2 0.47x–0.72x 新增判负（不要重试）

| 方向 | 结论 / 证据 | 文档 |
|---|---|---|
| 装饰器保留原签名 | 0.500：`@contextmanager`/`@singledispatch`/`@types.coroutine` 真的改变签名或返回类型；628 口径 500 → 496 | [frontend-gaps.md](frontend-gaps.md) §8.3 |
| `Sequence`/`Iterable` → 函数体内 `list[T]` | 0.506：类型层全绿但降级层跟着变，`sum_iter({6,7})` 输出 `0 0`（CPython `13 6`）——静默错值 | [frontend-gaps.md](frontend-gaps.md) §8.7、[nightly-2026-11-25.md](nightly-2026-11-25.md) §4 |
| `Fraction`/`Decimal` 与 `int`/`big` 混合运算 | 0.489 判负：`isinstance` 无法区分未装箱 double 与 int/big，运行期把位模式当 BigInt 指针读 | 归档 §3.x 结账、[frontend-gaps.md](frontend-gaps.md) §5 |
| `random` 分布逐字节 / `sys.getsizeof` / `functools.total_ordering` | 0.511 三项判负（算法链要逐字节复刻 / 实现细节不可比 / 编译期合成比较方法，弄错就是静默错值） | [nightly-2026-11-25.md](nightly-2026-11-25.md) §4 |
| 定值分析的 if 接线（三次尝试） | 0.719–0.722：套件 600/602、600/602、598/602；根因是槽类型决定存储/读取转换，要让具体类型穿过 if 合并需要独立的读取视图 | [unknown-convergence.md](unknown-convergence.md) §5、CHANGELOG 0.722 |
| `Symbol::ty` / `read_ty` 分离、pacer 改善并发 GC | 0.723：前者前提被反汇编数据否定，后者与 24% 无因果 | CHANGELOG 0.723 |
| GC 标记位外移 / 保守路径头部快路径 | 0.710 按符号归因证明 miss 不集中在标记位；0.711 用 `pad:u16` 的快路径 19 用例失败 + 3 段错误 | [concurrent-cycle-gc-design.md](concurrent-cycle-gc-design.md) §9.5 |
| P1-A 槽号 vcall 去虚拟化 | 0.530 候选未合并：按槽号跨类匹配不健全（合并后两个用例 OUTPUT DIFF），且 12 基准 IR 里 0 个 VCall、收益为零 | [experiment-switches.md](experiment-switches.md)「P1-A」 |
| 内嵌汇编器/链接器 | 0.478 定：另一个量级的工程，先让产物缓存把收益上限量出来（已量到热构建 23ms，扣启动 11ms） | 归档 §8.1 第 4 项 |
| 48 字节 RC 头 | 0.673 收尾结论：两个硬冲突（`marked` 还要存 young 下标；RSS 只 −6.7%），合流到 32 字节一步 | [mem-rc-header.md](mem-rc-header.md)、CHANGELOG 0.673 |

## 5. 每轮闸门（缺一不可）

```bash
# 日常：构建 + 套件 + difftest + check_size（tools/checkall.sh --quick）
flock /tmp/pyadamas-checkall.lock bash tools/checkall.sh --quick --jobs 8

# 提交前 / 大改：8 道闸门（构建 / 套件 / difftest / check_size / 12 基准×3 档输出 /
# 向量化自检 / git 状态 / perf 基线）
flock /tmp/pyadamas-checkall.lock bash tools/checkall.sh --full --jobs 8
```

- **并行度**（[testing.md](testing.md)）：`tools/checkall.sh` 默认 16、上限 16（`--jobs N` 或
  `PYADAMAS_TEST_JOBS` 覆盖）；它内部的 cmake 构建 `BUILD_JOBS=8`（可覆盖）；直接跑 `tests/run_tests.sh` /
  `tools/difftest.sh` 默认 nproc。本页示例用 `--jobs 8`（48 核机器，别打满）。
- **独占**：difftest 必须独占（共享 `/tmp/pyadamas-diff-cases` 与 modcache；checkall 内置 flock）；
  套件用独立构建目录（多人同时跑时各设各的 `SUITE_BUILD_DIR=build/gfix-*`）；整个闸门用
  `flock /tmp/pyadamas-checkall.lock` 串行化（避免构建/模块缓存互相踩）。

| 改动类型 | 必跑 | 说明 |
|---|---|---|
| 类型检查 / 降级 / 后端 / IR / 优化 | 套件 + **difftest（-O0 vs -O2）** | 推断放宽与优化遍的静默错值只有 difftest 能抓（§1 的唯一防线） |
| `runtime/` 内存路径、RC/GC、所有权/cleanup | 上述 + **ASan** + 语料对拍 + CPython 对拍 | ASan 只给生成程序插桩；能过滤就先用 `PYADAMAS_TEST_FILTER` 缩小，确实要全量再用 `PYADAMAS_TEST_JOBS=16`（ASan 抓不到自定义池的 UAF，0.470 吃过一次） |
| 只改文档/脚本/测试 | `git status` 干净即可 | 不跑测试（[AGENTS.md](../AGENTS.md) §2） |
| 只改性能（不进生成代码语义） | abbench 15 轮中位数 + `--perf` 指令数基线 | `instructions:u` 是确定性的，别用单次墙钟判回归 |
| 前端/类型检查接受面 | 加跑 `bash tools/frontend_baseline.sh` 四口径 | 数字带脚本 + 日期/CPython 版本 |

ASan 命令（先过滤缩小范围；确认要全量再放开）：

```bash
PYADAMAS_TEST_FILTER='<glob>' PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=16 \
    bash tests/run_tests.sh build/gfixa build/lead/pyadamas
PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=16 bash tests/run_tests.sh build/gfixa build/lead/pyadamas  # 确需全量时
```

- **CPython 对拍**（运行期/所有权改动）：`python3 tests/diff/run_diff.py --seeds 20`（见 [semantics-audit-playbook.md](semantics-audit-playbook.md)）。
- **每轮记录**：命令、结果、口径（机器 / CPython 版本 / 文件集）写进 CHANGELOG（版本号由 lead 分配）；**负结论也写**。
- 提交前可用 `CHECKALL_STRICT_GIT=1` 把「工作区干净」变成硬失败（多代理会话默认只提示）。
- 本轮实测的 `--quick --jobs 8` 数字见 §0；耗时随机器浮动，不写死。
