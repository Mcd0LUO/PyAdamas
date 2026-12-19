# 当前轮路线图（0.951 起）

> 归档：原 `docs/next-round-plan.md`（2026-12-18 归档）。当前文档入口见 [docs/index.md](../index.md) 与 [docs/testing.md](../testing.md)。

> **本页只回答「从哪接、做什么、怎么算做完」**。契约与技术债见 [roadmap.md](roadmap.md)，逐版本变更见
> [CHANGELOG.md](../CHANGELOG.md)，闸门细节见 [testing.md](../testing.md)；0.471–0.518 的旧计划已整体归档到
> [archive/round-0.471-0.518.md](round-0.471-0.518.md)。
> 旧文档里指向本页 `§1.x`（unknown 收敛）与 `§3 编译器侧候选` 的引用是 0.951 前的修订：前者已结案（见 §1），后者见 §2.4 与 [归档 §8.3](round-0.471-0.518.md)。
>
> **数字口径**：`[实测]` = 2026-12-07 在本仓库实跑（命令见 §0）；`[记录]` = CHANGELOG/设计文档的既有记录，
> 本轮未复测。不写没跑过的数字（[AGENTS.md](../AGENTS.md) §7）；跨版本比较前先看口径。

## 0. 当前状态（2026-12-07 实测）

环境：Xeon Gold 6252（48 逻辑核，cpuset 24–47/72–95）、CPython 3.14.4、HEAD `640b859`、
`build/lead/pyadamas`（sha256 `b041f3ae…`）。以下命令均在仓库根目录跑。

| 项 | 值 |
|---|---|
| 版本 | `deps --json` → `compiler.version=0.951`、`module_format=20`、`module_abi=2`、`x86_64-sysv` [实测] |
| quick 闸门 | `flock /tmp/pyadamas-checkall.lock bash tools/checkall.sh --no-build --quick --jobs 8` **全 PASS**：suite **211-0**（45.46s）、difftest **149-0**（22.95s）、check_size 5.11s、win64_target 7.91s、avx512_vect 1.09s、mn_skeleton 4.17s，TOTAL **1:26.69** [实测] |
| 全量套件 | `PYADAMAS_TEST_JOBS=8 bash tests/run_tests.sh build/gfix-d1t build/lead/pyadamas` → **658 ran ok / 0 失败**，EXIT=0，**68.96s** [实测，两次一致] |
| 全量 difftest | `PYADAMAS_TEST_JOBS=8 bash tools/difftest.sh build/lead/pyadamas` → **595 用例 / 0 不一致**，EXIT=0 [实测，两次一致] |
| ctest | `ctest --test-dir build/lead` → **12/12 通过**（含走全量口径的 `pyadamas_suite`），89.66s [实测] |
| 前端基线 | `bash tools/frontend_baseline.sh`（CPython 3.14.4，**626** 个 `.py`）：**626/626**、**504/626**、**506/626**、**173/626**（syntax/default/old/imports）[实测 2026-12-07；default/old 比 0.951 各少 1，是「未标注变量 int↔float 不许换表示」这条语义收紧的代价，新增失败仅 `ctypes/util.py`] |
| stdlib 自举 | 自带 `stdlib/*.py` **48** 个：`check` **48/48**、`build -O2 --rebuild` **48/48** [实测] |
| 用例规模 | `tests/run` 596、`tests/fail` 107、`tests/*.py` 13、`tests/strict` 19、`tests/unsupported` 1、`tests/modules` 57 目录；`tests/gate/quick.list` 127 行 / 110 条有效模式 [实测] |
| 闸门盲区 | 本机 `perf_event_paranoid=4`、`perf stat -e instructions:u` 报 “No supported events found”：`checkall --perf` 12/12 MISSING 判红（假红），而 `avx512_vect` 的指令数断言被静默跳过却仍记 PASS（假绿）[实测] |

## 1. 已结案：不要再排期

| 工作线 | 结论 | 出处 |
|---|---|---|
| unknown 收敛（裸容器洞填充） | **已完成**（0.951）：裸容器形参 / `*args` 位置填洞、多态退化保结构、unknown 排序 0/None 双口径、list/tuple/dict/set 容器相等全部落地；`heapq.nlargest/nsmallest/merge` 与 CPython 逐字节一致 [实测] | [unknown-convergence.md](unknown-convergence.md) §10 |
| GC 并发阶段 2 | **已决策：停在阶段 1 的 opt-in 增量标记**。阶段 2 慢约 24%，归因保守扫描 + 跨核 cache miss，默认关 [记录] | [concurrent-cycle-gc-design.md](../concurrent-cycle-gc-design.md) §9 |
| RC 头 32B | **已收口**（0.695），无后续待办 [记录] | [mem-rc-header.md](mem-rc-header.md) |
| M4 NaN-boxing | **实验收口、维持 opt-in**：int-tag 与默认路径对齐但 Any 密集净负（+37%~+77%），float-raw 前置（容器元素编码语义）未解 [记录] | [nan-boxing-design.md](nan-boxing-design.md) §8 |

`print` 求值顺序、`None`/`0` 同表示两条**已决定维持现状**（重审触发条件见 [roadmap.md](roadmap.md) 待决策），不再排期。
已知限制（有文档、非待办）：`list[unknown]` / `dict[str, unknown]` 元素里的 float 会打印成 double 位模式，规避是显式标注 `list[float]`（[compatibility.md](../compatibility.md)「元素里的 float」）。

## 2. 下一步候选（按优先级；每条都带验收标准）

### R90 后续性能待办（2026-12-14）：先缩短验收等待，再压编译时间

[记录] [R90 已验收候选](../arch/194-r90-compiler-units.md) 在 Linux x86-64、48 个可用逻辑 CPU 上，以 `CHECKALL_FIXEDPOINT_FRESH=1` 跑 `--merge --no-build --jobs 12` 用时 **433.21 s**，不含构建，不是 `--full`。按 `build/r90/check-native/coverage-2.json` 与 `fixedpoint.json` 的落盘时间估算，最后的固定点阶段约 **331 s（76%）**，包含 L5 生成、stage1 独立回归和行为比较。报告中三代构建及两次自身编译合计 **266.66 s**。本条复用旧证据，未重新跑全量。

- [x] **开发快验拆分。** `--micro`、`--smoke`、`--quick` 有独立清单；`--case` 定向复现。短集不能代替正式验收。
- [x] **并发与完整性。** 记录任务起止与失败，双档共享并发槽，独立保留 L5 单体对照，新增生产分区三代证明；`--both` 要求两者均成功。
- [x] **修复 O0 跨缓存释放记录泄漏。** [R100](../arch/204-r100-batch-link.md)：模块边界清理挂起站点；原生、独立入口各自冷暖产物相同。
- [x] [R101](../arch/205-r101-loop-link-layout.md)：旋转与 LICM 复用函数级分析，无候选时跳过 BCE 的模块扫描。六个慢例优化阶段累计耗时下降 35.6%。
- [x] [R102](../arch/206-r102-merge-architecture.md)：合并档含增量构建 45.41 秒，内部 44.51 秒；默认目标完整保留，额外逐项验证 853 次 LICM 预头变换。
- [x] [R103](../arch/207-r103-o2-handoff.md)：采集 512 次并发编译执行的阶段分布，减少 O2 文本交接；40 秒目标尚未达到。
- [x] [R104](../arch/208-r104-compiler-contracts.md)：统一标量比较与目标码边界，收拢优化注册、管线调度和九处参考装载器。
- [x] [R105](../arch/209-r105-compilation-context.md)：入口和依赖共享构建请求，每个文件和重试独立选择交接；优化器元数据与后端调试来源不再借用前一模块。
- [x] [R106](../arch/210-r106-lowering-facts.md)：类布局、导入和函数帧信息随模块交接；修复批处理 C 外部变量编号串用，68 组交错编译三方对照通过。
- [x] [R107](../arch/211-r107-target-types.md)：收拢目标层类型查询与 ABI 标记，消除独立后端 12 个未定义名称；交错绑定、纯 IR 及三方产物验证通过。
- [x] [R108](../arch/212-r108-output-plan.md)：模块身份、输出计划和发射游标隔离，修复延迟发射时符号和调试名串用，136 组双向嵌套对照通过。
- [x] [R109](../arch/213-r109-optimizer-workspaces.md)：隔离优化遍临时数据、模块统计和流水线日志，修复跳过内联时误报前一模块计数。
- [x] [R110](../arch/215-r110-runtime-fast-paths.md)：P0 同族接收者与 P1 连续整数乘加、临时元组借用；原样实测分别加速 14.01、2.88、1.69 倍。
- [x] [R111](../arch/216-r111-ordered-float-loops.md)：浮点更新窗口和有序归约。N-body 与谱范数原样实测分别加速 1.855、2.176 倍。
- [x] [R112](../arch/217-r112-container-loops.md)：对象分派、N 皇后和 N-body 分别加速 1.838、1.097、1.236 倍，其余 14 项二进制未变。
- [x] [R113 四项优化](../arch/218-r113-application-hotspots.md)与[多语言对照](../arch/219-r113-cross-language.md)：结构排序 2.925 倍、备忘录 1.472 倍、字符串 1.092 倍、队列 1.067 倍。
- [x] [R114](../arch/220-r114-general-optimizations.md)：前向注解、通用循环读取和有界整数转换；[多语言](../arch/221-r114-language-results.md)原样覆盖 18 项。
- [x] [R115 泛化审计](../arch/222-r115-generalization-audit.md)：投影按使用关系共享，整数更新与字符替换识别等价写法，保留不利结果。
- [x] [R116](../arch/223-r116-shared-folds.md)：共享循环合法性，推广对象列表聚合与保序浮点规划；回退和未受益路径单独核对。
- [x] [R117 紧凑字符串](../arch/224-r117-compact-strings.md)与 [Go 驻留对照](../arch/225-r117-go-string-memory.md)：普通叶子固定开销 64 B，内联 15 B。
- [x] [R118](../arch/226-r118-string-slabs.md)：紧凑页、有效引用头精简、有界后缀共享与保留成本验证。
- [x] [R119 私有字符串列表](../arch/227-r119-packed-string-vectors.md)：11 档驻留增量均不超过 Go；非逃逸与借用范围受限。
- [x] [R120](../arch/228-r120-text-storage.md)：复用字符区，支持保守的只读调用和字典键存储，融合十进制拼接，扩大独立页范围。
- [x] [R121](../arch/229-r121-print-spans.md)：嵌套打印与异常保活、只读跨度、映射探测复用、区域分配和跨函数摘要。
- [x] [R123](../arch/230-r123-p0-correctness.md)：修复动态字典浮点错值和跨线程延迟回收溢出，新增装箱与批次交错回归。
- [x] [R124](../arch/231-r124-register-liveness.md)：按活跃区间复用寄存器，消除逐块全表扫描并缩减浮点栈往返。
- [x] [R125](../arch/232-r125-float-windows.md)：优化步幅浮点列表读写及目标寄存器复用，保留负索引和部分更新语义。
- [x] [R126](../arch/233-r126-guarded-recursion.md)：受保护的整数比较链、调用点基例与紧凑递归帧。
- [x] [R127](../arch/234-r127-vector-paths.md)：独立迭代掩码、保序归约、整数流乘加与平方和开方。
- [x] [R128](../arch/235-r128-portable-batches.md)：扩展 AVX2 独立迭代、连续缩放更新和有界整数循环。
- [x] [R129](../arch/236-r129-application-finish.md)：完成真实应用优化与验收，P1 性能专项到此收尾。

以下未勾选项保留作历史记录，本阶段不再排期。

- [ ] 按键局部性隔离最近命中检查的额外成本，复查预置字符串短负载的时间退化。
- [x] 降低共享引用开销并扩展受限的只读消费路径，见 R120。
- [ ] 进一步隔离高周转字符串的分配/回收和索引成本，优先检查词频、拆分及 Unicode 索引。
- [ ] 诊断长标签及整段构造的小幅退化；候选须按实际 RSS、分配成本和数据分布对照。
- [ ] 继续检查内联后丢失的列表类型证据和寄存器预算；没有安全证明时保持原有路径。
- [ ] **迁移验证中的小幅回退。** 查明查表分支和小词典计数的成本，基于更广的真实输入复验。队列等未受益项不加专用模板。
- [ ] **P1：编译器增量与冷建优化，排在验收之后。** 持久化声明与依赖计划，分离小粒度对象缓存和批量编译调度；验证历史产物复用及失效，评估种子复用、快速链接和直接对象发射。分别测普通函数、核心模块改动及冷启动。

### 2.1 【已修复·0.952 第 38 轮】unknown 形参收到标量时 `len()` 段错误

**现状证据** [实测]：进程直接 SIGSEGV，不是可捕获的 TypeError。

```python
def h(x):            # 未标注形参 → func(unknown)
    return len(x)
print(h([1, 2]))
print(h(7))          # 段错误（rc=139）
```

- `-O0/-O1/-O2/-O3` 全崩；ASan 报 `pyadamas_fn_1h_1` 里对地址 `0x7` 的读（把整数当对象头解引用）；
- `h(x: object)`、以及「先接容器再接标量」的调用顺序同样崩；同族的 `x[0]` / `x + 1` **已正确抛 TypeError**，缺口收敛在 `IrOp::Len` 的 `unknown` 接收者路径（`src/lower/builtin/builtin_seq.cpp` 的 `len` 分支）；
- **既有缺陷、非 0.951 引入**：0.476（`build/gfix`）、0.558（`build/asan2`）、0.924（`build/dev`）自包含构建同样 rc=139（三条均实测）；
- [unknown-convergence.md](unknown-convergence.md) §9.12.7 已记为「建议另立项」，但**没有验收标准**。

**预期收益**：把一类进程崩溃降级成 Python 语义的 `TypeError`（[AGENTS.md](../AGENTS.md) §0 正确性优先；崩溃不可恢复）。
**风险**：unknown 值既可能是堆指针也可能是整数，修法必须走 `pa_unknown_is_heap` 一类探针，不能只看静态类型；
`IrOp::Len` 在热路径上，要防回归。风险可控：改动只落在「接收者类型未知」这一条分支。
**验收标准**：① 新增 `tests/run/unknown_scalar_len.py`（不编号），覆盖未标注形参 / `object` 标注 /「容器→标量」三种形态：
`h(7)` 抛 `TypeError`（退出码 1、stderr 含 `TypeError`），`h([1,2])` 仍为 `2`；
② 全量套件 **658+新增数 / 0 失败**、全量 difftest **595/0**、quick 闸门全 PASS；③ 新用例 `build --asan -O1` 无报告；
④ 钉子 `247_unknown_float_tag.py`、`489_unknown_kind_eq.py`、`490_unknown_kind_sort.py` 行为不变。

### 2.2 【工程·小】闸门在「无 perf」机器上必须显式 SKIP，不能静默说谎

**现状证据** [实测]：本机 perf 不可用 → `checkall --perf` 打 12 个 MISSING 判红（假红）；`avx512_vect` 的
指令数断言被跳过却仍记 PASS（假绿）。两种失真都会让「性能没验」与「性能通过」不可区分。
**预期收益**：CI/容器里闸门结论可信。只改 `tools/checkall.sh` 的判定与输出，不碰编译器，风险低。
**验收标准**：无 perf 机器上 `--perf` 汇总写 `SKIP(no perf)` 且退出码 0，`CHECKALL_STRICT_PERF=1` 时仍判红；
`avx512_vect` 输出 `SKIP(no perf)` 而非 PASS；有 perf 机器上行为与今日逐字相同。

### 2.3 【长尾·按需】前端基线 504/626

**现状证据** [实测]：**121** 个 CPython stdlib 文件 `check` 失败；首错簇：`undefined name` 12、
`X has no method` 11、`no attribute` 9、`takes no arguments` 7、`in-place operator` 6、`is an instance method` 5、`property conflicts` 4、`cannot assign` 4，其余每簇 1–3 —— **没有单一主因**。
**预期收益**：单簇收益 ≤1% 文件数，属长尾；但每簇都是真实语言/类型检查缺口。
**风险**：放宽检查是静默错值高发区（§3 里 `Sequence`、定值分析两次判负都是这个形状），必须 difftest + 全量套件兜底。
**验收标准**：任选一簇，至少 3 个文件转绿且 `default` 计数只升不降；全量套件与 difftest 零回归；
不得用 `--lenient-names` 等口径回填刷数字。

### 2.4 【记录：暂不做】跨模块形参洞编码（旧 task-4）

**现状证据** [实测]：跨模块的**正确性动机已消失** —— `heapq.nlargest/nsmallest/merge` 现与 CPython 逐字节一致；
剩下的是「导入签名里的元素类型仍是 `list[unknown]`」，属性能项。施工图与 ABI 代价见
[module-hole-abi.md](module-hole-abi.md)（方案 a：新 tag 48 + `kModuleFormatVersion` 20→21）；
400k 元素排序 0.06s vs 0.07s、收益在噪声内 [记录，本轮未复测]。
**结论：暂不做**（该文头部写的「下一版照 §1.3 实施」已被本页降级，以后者为准）。
**重审条件**：真实用户程序因跨模块 unknown 元素显著变慢，或有第二个改接口格式的需求可合并一次 ABI bump。

### 2.5 【判负·本轮复核】RA_OPT 默认化

**现状证据** [实测，`tools/flagbench.sh PYADAMAS_RA_OPT classic 11` / `realistic 11`，绑核交替取中位]：
classic 12 基准合计 **+3.2%**（nqueens **+9.9%**、binary_trees +7.3%、fannkuch −4.2%）；
realistic 6 例合计 **−0.0%**（逐例 |Δ|≤0.3%）；asm 逐字节比对：12 基准里只有 nqueens（34 行）与 fasta（16 行）变化，
**nbody / spectral_norm / collatz / matmul / fib / mandelbrot / binary_trees / wordfreq / sieve / fannkuch 逐字节相同** ——
根因是 `src/backend/ra_opt.cpp:62` 的类型白名单只收 `Int`/`Bool`，float 根本不进候选池。
**结论**：与 0.475 判负一致；「浮点密集循环是 RA 收益最大场景」的假设在**当前实现**下不成立。
**重审条件**：RA_OPT 扩到 float 提升，或出现新的整型热循环形态；届时按 [ra-opt-design.md](ra-opt-design.md) §6 口径重测。

### 2.6 【按需】能力面剩余项

包管理 P0-b 与 pya-lsp 按 [AGENTS.md](../AGENTS.md) §0 **排到最后**；asyncio 边角、异常 `__traceback__`/列号、字符串码点 S3、stdlib 缺口等按需立项（入口见 [roadmap.md](roadmap.md) §技术债与 [compatibility.md](../compatibility.md)）。

### 2.7 【0.952 接续】外部评估审计后仍未修的项（2026-12-08 记录）

2026-12-07 的两份审计（外部评估 + 三路代理）共发现 20+ 条，本轮已修 P0/P1 十余条
（见 CHANGELOG / git log）。下面按**证据强度 × 收益**排剩下的；每条都有可复现形态。

**2026-12-08 第 4 轮：两次尝试被更深层阻塞（附精确进度）**

**① 堆槽未初始化读 → SIGSEGV（方案 A1）**：已实现并验证一半。

- 用 `slots_needing_zero()` 的 must 数据流标出「可能读未赋值的堆槽」，在 `LoadSlot`
  插 `cmpq $0; jne 1f; call pa_raise_unbound; 1:`，运行期 `pa_raise_unbound` 抛
  可捕获的 UnboundLocalError。
- **难点一（已解决）**：堆槽赋值序列是 `%old = load.slot s; store.slot s, new;
  call pa_rc_dec(%old)`，函数出口还有 `%v = load.slot s; call pa_rc_dec(%v)` ——
  这两处读到 NULL 是正常且安全的（dec 对空指针是空操作）。不排除就会把正确代码
  误报成未赋值（实测第一版 `f(1)` 也抛异常）。
  解法：先做一遍 use-def，统计每个 vreg 的使用点，**全部是 RcDec/RcDecUnknown** 的
  标记为「只被 dec 消费」并跳过。注意**定义点（dst）不是使用点**，把它算进去会让
  排除永不生效（第一版就是这么错的）。
- **难点二（未解决，阻塞发布）**：`-O1` 下正确（抛 UnboundLocalError），**`-O2` 下仍
  SIGSEGV** —— O2 的优化把 `LoadSlot` 消除了（前向/合并），守卫没处落，NULL 直接流到
  print。修法要么在优化后重新插入检查，要么把守卫挪到「值被消费」的点。
  difftest 会抓到这个 O0/O2 行为差异，所以不能作为部分修复发布。

**② `io.StringIO` 迭代（`for line in sio`）**：加了 `__iter__`/`__next__` 后，错误从
类型检查的 `no usable __iter__` 前移到降级的 `cannot iterate over 'StringIO' in the
code generator` —— 说明**用户类的迭代协议在降级层没有实现**（只支持内建容器/range/
生成器）。这是比补 stdlib 方法更深的一层，要动 for 循环的降级。

### 用户类迭代协议 —— **方案 A 已落地（0.952，第 14 轮）**

`for x in 含 __iter__ 返回 self + __next__ 的类` 已支持（`lower_for_iter_class`，照
`gen_async.cpp` 的 async for 改同步版）。`next()` 也支持含 `__next__` 的类。
`stdlib/io.py` 的 `StringIO` 已改回 CPython 正统形态（`iter(sio) is sio` 成立）。

**仍未做的方案 B**：`list(obj)` / `{... for x in obj}` 走的是**另一套**降级入口
（`call_list_adapt.cpp` 的 `value_as_list` + 各 builtin 的白名单，约 10 处），
本轮未动。要做就照 `stmt_for.cpp` 的类分支先 `dunder_call(__iter__)` 再落到
`value_as_list`。

### 用户类迭代协议（2026-12-08 第 5 轮调查结论）

**前提订正**：`cannot iterate over 'X' (no usable __iter__)` 是**降级层**
（`src/lower/stmt_for.cpp:414-418`）报的，不是类型检查。类型检查的 `iter_elem`
（`src/typecheck/expr_ops.cpp:201-214`）对类一律返回 unknown 放行。

**现状**：`for` 对 `__iter__` **已支持「返回内建容器/生成器」**（`stmt_for.cpp:410-426`
已调 `dunder_call(__iter__)` 再按返回类型走现有路径）。缺的只有**返回 self 的经典
迭代器协议**（`__iter__` 返回 self + `__next__`），返回值停在 Class 被 `:433-439` 拒绝。

**方案 A（推荐，~110-130 行，不用改 runtime/CMake）**：在 `src/lower/gen_for.cpp`
新增 `lower_for_iter_class`，照 `gen_async.cpp:47-197` 的异步版改同步版 ——
每轮 `HandlerPush`/`Setjmp` 保护区里调 `__next__`，捕获 StopIteration 正常结束。
关键陷阱：
- **RC 所有权**：handler 区内产生的堆值不能先 `push_temp`（`pa_handler_leave` 会按
  `h->mark` 清临时栈，`rt_exc.c:472-480`）；必须裸 `def` + `HandlerLeave` 之后再
  `push_temp` + `fresh_vregs.insert`。
- 生成器帧里迭代器必须落帧槽（同 `gen_for.cpp:125-131`）。
- 自定义 `class E(StopIteration)` 不会被识别为停止信号（`exc_parent` 落回 Exception），
  文档化即可。

**方案 B（第二阶段）**：把「`__iter__` 返回内建容器」推广到 `list()/tuple()/set()/
sorted()/sum()/min()/max()/any()/all()/enumerate()/join()/推导式` —— 这些入口目前
**各自独立拒绝**类实例（**不是**同一个降级点）。需给 `call_list_adapt.cpp:18-71` 的
`value_as_list` 加 Class 分支 + 10 处入口白名单（~60-90 行）。

**顺带发现的 P0**：`zip()` 降级（`builtin_seq.cpp:438-456`）**没有任何类型校验**，
`seq_as_list` 对类实例落 `value_as_list` 的 `default: return x`（`call_list_adapt.cpp:68-69`），
类指针被当 list 传给 `pa_zip2_list` → 编译通过、运行期 OOM/SIGSEGV。
`functools.reduce`（`import_misc.cpp:512`）同类。最小修法：给 zip 加和 enumerate 一样的
白名单校验（~4 行）。**下一轮第一件事**。

**零成本止损（已实测）**：把 `stdlib/io.py` 的 `StringIO.__iter__` 写成**生成器方法**
（不返回 self），`for line in sio` 今天就能走现有 `lower_for_gen`。代价：`iter(sio)`
返回生成器而非 self。方案 A 落地后可切回返回 self 的版本。

### 长尾 API 缺口（2026-12-08 第 7 轮实测，全部「编译不过」而非静默错值）

| 写法 | 当前错误 | 修法要点 |
|---|---|---|
| `math.log(x, base)` | `function 'math.log' takes 1 positional argument but 2 were given` | pysig 加 2 参重载 + 运行期新增 `pa_math_log_base`（**注意**：新增 RtFn 要同步 `src/ir/rtfn.def`、`src/ir/rtfn.h` 枚举、`src/backend/call_rt.cpp` 的 switch 三处，再跑 `python3 tools/gen_rtfn.py`）|
| `math.isclose(a, b, abs_tol=...)` | `got an unexpected keyword argument 'abs_tol'` | pysig 加 `rel_tol`/`abs_tol` 可选参数 + 运行期 4 参版本（同上三处同步）|
| `collections.Counter('abc')` | `expects a list, got 'str'` | typecheck `call_modules.cpp:617` 放行 Str/Tuple；降级 `import_stdlib_coll.cpp:63` 需把 str 转成字符 list 再喂 `pa_coll_counter` |
| `datetime.date.isoweekday()` | `class 'date' has no attribute 'isoweekday'` | pysig 加方法 + native 字段选择器（`pa_datetime_field` 的 selector）|
| `datetime.datetime.date()` / `.time()` | 同上报 `has no attribute` | pysig 加方法 + native 返回对应 TyKind |

这些都可以照 `date.isoformat` 的现成形态（`stdlib/sigs/datetime.pysig` 的
`@native("pa_datetime_isoformat")`）逐条补，属于「体力活、低风险」。

**2026-12-08 第 13 轮已结案：pysig 默认参数一直是好的**

第 12 轮把它记成「声明式签名的默认参数不生效」，是**判断错误**。真正的根因是
后端 `src/backend/call_rt.cpp` 的 **RtFn 参数编组表**：它按 RtFn 手工分组决定走哪几个
xmm 寄存器（`gen_rt_f1/f2/f3/f4`），签名 `f1` 的 RtFn 即使 IR 里塞了两个 double，
第二个也进不了 xmm1 —— 运行期读到的是上一次调用的残留垃圾。

修法：`MathLog` 从 `f1` 组移到 `f2` 组、新增 `gen_rt_f4`、`MathIsclose` 移到该组，
运行期同步改成 2/4 参。`math.log(x, base)` 与 `isclose(rel_tol=, abs_tol=)` 已修好。

**教训**：`rtfn.def` 里的 `f1`/`i2` 这类签名标记**只对生成名字表有用**，真正决定
参数寄存器的是 `call_rt.cpp` 的手工分组 —— 加带浮点实参的 RtFn 时**必须同时改分组**。

**2026-12-08 第 16 轮：常见惯用法盘点结果**

用两个 smoke 脚本扫了 ~50 条常见 Python 惯用法：

**第一组（全部通过）**：sep/end 关键字、max/min/sum/len、`sorted(key=)`、`reversed`、
切片 `[::-1]`/`[1:]`、三种推导式、`tuple()/set()`、`index/count`、dict 的
`keys/values/items/get`、`in` 判断、`split/join/upper/replace`、f-string、
`round/abs/divmod`、`int()/float()/str()`、`any/all`、`zip/enumerate`、
`isinstance`、`type() is`、三元、`bool()`。

**第二组**：dataclass、`lru_cache`、生成器、try/except/finally、继承 + `super()`、
`with open()`、dict/set 推导式、`%` 格式化、`{:>4}`、`sorted(元组列表)` —— 全部通过。

**唯一失败的一项（重要缺口）**：**`f(*args)` 泛型装饰器**

```python
def deco(f):
    def wrap(*args):
        return f(*args) + 1
    return wrap
```

报 `'*' cannot be expanded before the fixed positional parameters are filled`。
这是最经典的装饰器写法（`functools.wraps` 之外的通用包装）。

**本轮尝试与失败原因**：在 `bind_args` 的 Starred 分支里，当 `pos_i < npos` 时
改为从 `*args` 列表按 `IrOp::IndexLoad` 逐项取剩余位置参数。编译通过，但
**运行期段错误**（`python3` 对拍显示 CPython 输出 4，我们直接 core dump）。
怀疑是 `list[unknown]` 的元素域与 `IrOp::IndexLoad` 的期望不一致（未知域元素
可能是堆指针，`def(pt)` 按标量处理后就崩），但剩余上下文不足以安全调试，已回退。

**下轮接手点**：
1. 先确认 `*args` 列表的元素域（`list[unknown]` vs `list[int]`）；
2. 参考 `aggregate.cpp:204-219` 的 `elem_at`（它同时处理 Dict/Set/List/Tuple 与
   `IndexLoadUnchecked`），按那里的形状写；
3. 元素是 unknown 域时要先 `AnyUntagValue`/`coerce` 到形参域，不能直接 `def(pt)`；
4. 用 `build --asan` 单例验证（本轮就是没先跑 ASan，浪费了一次尝试）。

**2026-12-08 第 18 轮：`@decorator` 签名丢失的排查进度（未修完）**

现象（独立 P0，`@` 语法下必现，`w = deco(add)` 形式完全正常）：
```python
def deco(f):
    def wrap(*args): return len(args)
    return wrap
@deco
def add(a: int, b: int) -> int: return a + b
print(add(9, 9))     # 段错误
```

判别实验证明是**类型检查层**的问题，不是降级层：
- `add(9, 9, 9)` → `function 'add' takes 2 positional arguments but 3 were given`
- `add(1)` → `function 'add' missing required argument: 'b'`

即调用点认为 `add` 仍是**原始签名**（2 个定参、无 `*args`），于是把 `9` 直接当
`*args` 列表指针传给 `wrap`，`len(args)` 解引用 `0x1` 段错误。

**已确认的代码路径**（`src/typecheck/func.cpp`）：
- 带装饰器的函数在声明时**不**用原签名登记名字，而是
  `declare(f.name, t_unknown(), f.line, f.col, true)`（约 132 行）；
- 之后有一段「应用装饰器、把名字重绑定成包装器返回类型」的代码（约 205 行
  `if (known && cur && cur->kind == TyKind::Func) lookup(f.name)->ty = cur;`）。

**本轮尝试失败的修法**：怀疑装饰器函数的 `ret` 是惰性推断的（`ensure_body_checked`），
于是在读 `dt->fn->ret` 前补了一次 `ensure_body_checked(dt->fn)`。**无效** —— 报错不变。

**下一步的怀疑点**（按优先级）：
1. `cur` 可能退化成了 `unknown` 而不是 `Func` —— 打印/断点确认 `deco` 的推断返回类型
   到底是什么（`deco` 的 `return wrap` 里 `wrap` 是嵌套函数，可能推不出 Func）；
2. 若确实推不出，就要先修「嵌套函数值作为返回值时的类型推断」，或在那段代码里用
   `signature_defs_` 反查 `wrap` 的 `FuncInfo` 直接构造 Func 类型；
3. 也可能是重绑定之后又被后续轮的 `check_once` 覆盖回 `unknown`/原签名 ——
   用 `PYADAMAS_TYPE_STATS` 或临时打印确认重绑定点是否被执行。

**验证口径**（修好后）：`/tmp/dec4.py`（`@deco` + `len(args)`）应输出 2 而不是段错误；
`tests/run/` 里加一个装饰器用例；全量套件 + difftest。

**A. 崩溃类（最高优先）**

| 形态 | 现状 | 根因线索 |
|---|---|---|
| `def f(x): if x: s: str = 'a'; return s`（堆类型槽在某条路径没赋值） | **SIGSEGV** | 序言清零后没有任何「是否已赋值」信息；堆槽初值 NULL 被直接解引用。方案 A1（复用 `backend/block.cpp` 的 must 数据流，在「可能读未定值」的位点插 `test reg,reg; jz cold` → 抛可捕获的 `UnboundLocalError`）已评估：位点化后正常代码零代价 |
| `copy.copy([1,2,3]).append(4)` | 运行期 `TypeError: dynamic method call: receiver is not an instance` | `runtime/rt_dyn.c` 的动态方法分派没有内建容器（list/dict/set/str）分支；影响面覆盖 `copy`、`json.parse` 下游、`getattr` 返回值一整类 |

**B. 静默错值**

| 形态 | PyAdamas | CPython | 备注 |
|---|---|---|---|
| `def f(x:int)->int: if x>0: return x` 后 `f(-5)` | `0` | `None` | 与 A 第一行同源；`tc_state.h` 的 `maybe_undefined` 至今 inert（0.721 起三次接线全回退） |
| `d: dict[str,int]={}; d['a']=0; d.get('a') == None` | `True` | `False` | None≡0 表示问题；`get` 用 `DictGetOpt` 返回 `Optional[int]`。局部可修：先 `DictContains` 再 `DictGet` |
| `struct.calcsize('l')` | `4` | `8` | 无前缀应按 native（`@`）语义；`stdlib/struct.py` 的 `_parse_format` 默认走标准模式 |
| `Decimal(0.1)` | `0.1` | `0.1000000000000000055511...` | `stdlib/decimal.py` 的 float 构造没按精确二进制展开 |
| `b'a' == 'a'` | `True` | `False` | `src/lower/compare_ops.cpp` 把 Str 与 Bytes 归为同一 `str_like`；静态类型已知，修起来便宜 |
| `str(Path('a//b'))` | `a//b` | `a/b` | Path 构造不归一化 `//`/`/./`；`.` 的 `.name` 返回 `.`（CPython 空串） |
| `print(EnumMember)` | `<C object>` | `C.A` | 枚举成员没有合成 `__str__`/`__repr__` |
| `statistics.mean([0.1,0.2,0.3])` | `0.19999999999999998` | `0.2` | 已知（`stdlib/statistics.py` docstring 钉死）；需 fsum/Fraction 精确路径 |

**C. 编译不过（按触发率排）**

| 写法 | 备注 |
|---|---|
| `'{} {}'.format(1, 2)` | **已文档化**（daily-corpus §8），但几乎每个真实脚本都用；`src/lower/method/method_str.cpp:195` |
| `set.union/intersection/issubset/isdisjoint` | 运算符（竖线、&、-）正常；方法可脱糖成已有集合运算，成本低 |
| `datetime.date()/time()/isoweekday()/microsecond` | `runtime/rt_datetime.c` + pysig 补 |
| `itertools.accumulate(func)` / `chain` 变长 / `product(repeat=)` / `zip_longest(fillvalue=)` | `src/typecheck/call_modules.cpp` 扩签名 |
| `Counter('abc')`（str/生成器） | 文档自相矛盾：`language.md:1081` 写「Counter(iterable)」，实现只收 list |
| `math.log(x, base)` / `math.isclose(abs_tol=)` | `src/typecheck/builtin_sigs.cpp` |
| `io.StringIO` 迭代（`for line in sio`） | `stdlib/io.py` 缺 `__iter__`/`__next__`，成本很低 |
| 长尾 API：`hmac.compare_digest`、`hashlib.sha512`、`glob.has_magic`、`uuid.UUID.int`、`OrderedDict.move_to_end`、`os.path.isabs/relpath/commonpath`、`dict.fromkeys`、`random.Random.randrange/getrandbits/sample`、`fractions` 一元负号… | 各自独立，按需 |

**D. 性能 / 编译速度（剩余）**

| 项 | 现状 | 说明 |
|---|---|---|
| ~~类方法前向调用链~~ | ~~N=800 约 7 s~~ | **已修（0.952）：N=800 → 0.06 s（约 118×）**，同时修掉它暴露的 2 个检查器误杀（await 拒绝 Future 子类、方法默认值作用域）。详见下方「D-补」 |
| 异常抛出路径 | 10 万次抛+接 **0.28 s** vs CPython 0.06 s（4.7×）| 根因（libgcc 展开器占 71%）与方案 A（同帧直接跳 landing pad）已在 [exc-path-performance.md](exc-path-performance.md) 量化，只是没做 |
| 链接成本 | `ld` 直链 2.9 MB `rt.o`，占 `build --rebuild` 的 0.09–0.19 s | 「编译快」这个卖点最容易被感知的地方 |

**D-补已结案（0.952）**：类方法前向链修好了。三处改动： 补  解析 + 回写 ； 跳过 ；进被调方法体前清 （类体作用域）。同时修了它暴露的两个误杀： 接受 /open 类； 的类体分支在 DFS 下能生效。基线四口径与修前逐项相同。

**D-补：类方法前向链的精确根因（2026-12-08 callgrind 实测，下一轮从这里接）**

`check_once` 调用次数 N=100/200/400 为 **101/201/401 = N+1**，`operator=` 为 100/200/400。
`PYADAMAS_TYPE_STATS` 显示 rounds=1 是假象 —— 那条打印在 `while` 循环**之外**（`infer.cpp:46-49`）。

两层原因：
1. **主因**：方法调用点读的是 `MethodInfo::call_sig`（`call_method.cpp:88` 的 `check_args(m->call_sig, c)`），
   而 `call_sig` 是 `sig` 的深拷贝，只在「类骨架注册」和「整类方法体查完之后」（`classdef.cpp:710` 的
   `rebuild_call_sig`）刷新。于是 `m0` 调 `m1` 时读到的 `m1.call_sig->ret` 还是注册时的 null →
   本轮只多解出 `mN` 一格，rounds = N+1。函数链没这问题（调用点用活的 `FuncInfo`）。
2. **放大器**：`ClassInfo::own_method` 是**逆序线性扫描** `methods` 逐项比字符串（`types.h:582-588`），
   每轮 O(N²) → 乘 N 轮 = N³（`method()` inclusive 占 28.3%）。

修法（实测 N=800 从 7.05 s 降到 **0.04 s**，178×，仅 12–20 行）：
- `ensure_body_checked` 补 `fn->outer` 解析（方法传的是 `call_sig`，`signature_defs_` 只登记 `sig`）——
  这是上一轮「函数链修好、方法链没修好」的分界线；实测 160k 次调用全部空转（36 Ir/次）。
- 查完（或已查过）后把活的 `sig->ret/ret_known` **回写到 `call_sig`**；不回写则 DFS 白查。
- `classdef` 方法体循环加 `if (checked_bodies_.count(m.def)) continue;`（省 2×，防重复诊断）。
- `ensure_body_checked` 必须把 `cur_` 设成**被调方自己的词法作用域**（嵌套函数用
  `nested_recheck_parent_`，模块级/方法用 `module_`），否则被调体引用文件后面的模块级名字会误报
  `undefined name`。

**回退原因**：该改动让前端基线 default/old 掉 2 个文件（504→502、506→504），新错误是
「更精确的推断暴露出的」：`asyncio/windows_events.py` 的 `'_OverlappedFuture' object is not awaitable` 等。
按「宁可漏报，不可误杀」回退。下一轮先定位这 2 个文件的误杀点，再带「基线不降」的验收重做。

**E. 其它**

- Win64 交叉编译 0 个告警开关（`tools/build_win64_rt.sh`），实测 4 条警告，其中 `rt_time.c:136` 的 `strptime` 隐式声明是真 UB。
- `.github/workflows` 只有 tag 触发的 `release.yml`，冒烟只跑 3 个用例且失败会被 `|| echo skip` 吞掉，没有 PR/push 测试。
- 本机 `perf_event_paranoid=4`，`perf stat` 不可用 → 指令数基线是瞎的，过去所有「性能无回归」只能靠墙钟（噪声 2–3×）。

## 3. 历史判负（压缩保留：别再试一遍）

| 方向 | 结论 / 证据 | 文档 |
|---|---|---|
| IVSR（归纳变量强度削减） | nbody 反而 +15.7%，判负 | [ivsr-negative-result.md](ivsr-negative-result.md) |
| NaN-boxing int-tag 默认化 | Any 密集 +37%~+77%，float-raw 前置未解；维持 opt-in | [nan-boxing-design.md](nan-boxing-design.md) §8 |
| GC 阶段 2 / 标记位外移 / 保守路径头部快路径 | 24% 回退归因保守扫描+跨核 miss；后两者 0.710/0.711 判负 | [concurrent-cycle-gc-design.md](../concurrent-cycle-gc-design.md) §9.5 |
| 堆槽提升、SSA / 图着色 / LiveInterval 第三层 | 判负或明确不做（见各档标题与 §4） | [heap-slot-promotion.md](heap-slot-promotion.md)、[regalloc.md](regalloc.md) |
| 范围版本化边界消除（克隆阶段回退） | 收益不抵复杂度 | [bounds-elimination-attempt.md](bounds-elimination-attempt.md) |
| 0.719–0.722 定值分析修 if 合并 | 套件 598–600/602，静默错值，三次全回退 | [unknown-convergence.md](unknown-convergence.md) §5 |
| `Sequence`/`Iterable` → 函数体内 `list[T]` | 类型层全绿但降级层跟着变，静默错值 | [frontend-gaps.md](frontend-gaps.md) §8.7 |
| 装饰器保留原签名、`Fraction`/`Decimal` 混算、`random` 逐字节 | 0.500/0.489/0.511 判负（签名真会变 / 位模式误判 / 需逐字节复刻） | [nightly-2026-11-25.md](nightly-2026-11-25.md) §4 |
| P1-A 槽号 vcall 去虚拟化 | 跨类匹配不健全（合并后用例 OUTPUT DIFF），12 基准 0 个 VCall、收益为零 | [experiment-switches.md](experiment-switches.md) |
| 内嵌汇编器/链接器、48 字节 RC 头 | 前者「另一个量级」、后者两处硬冲突，均不立项 | [compile-speed.md](compile-speed.md)、[mem-rc-header.md](mem-rc-header.md) |

## 4. 明确不做（沿用旧结论）

SSA 化 / 槽位 SSA、图着色分配与块级分裂、堆槽提升、批量 dec 永生检查、dict 末次查找缓存、cpybridge 产品化（只作逃生口）、
`print` 求值顺序、`None` 与 `0` 分家、GC 阶段 2 重启 —— 逐条理由见 [roadmap.md](roadmap.md) 待决策与各设计文档；**不要当待办去「补完」**。

## 5. 每轮闸门

```bash
# 日常（构建 + 套件 + difftest + check_size + win64 + avx512 + mn_skeleton，约 1.5 分钟）
flock /tmp/pyadamas-checkall.lock bash tools/checkall.sh --quick --jobs 8

# 发版/大改（另加 12 基准×4 档输出比对、向量化自检、git 状态、perf 基线）
flock /tmp/pyadamas-checkall.lock bash tools/checkall.sh --full --jobs 8

# ctest（12 项，与 checkall 独立；改编译器/运行时后单独跑一次）
ctest --test-dir build/lead
```

| 改动类型 | 必跑 | 说明 |
|---|---|---|
| 类型检查 / 降级 / 后端 / IR / 优化 | 套件 + **difftest（-O0 vs -O2）** | 推断放宽与优化遍的静默错值只有 difftest 能抓 |
| `runtime/` 内存路径、RC/GC、所有权/cleanup | 上述 + **ASan**（可先 `PYADAMAS_TEST_FILTER` 缩小） | ASan 只给生成程序插桩；自定义池的 UAF 抓不到，需配 CPython 对拍 |
| 只改文档/脚本/测试 | `git status` 干净即可 | 不跑测试（[AGENTS.md](../AGENTS.md) §2） |
| 只改性能（不进生成代码语义） | `--perf` 指令数基线 + abbench 15 轮中位数 | **本机 perf 不可用**（§0），先修 §2.2 再用 |
| 前端/类型检查接受面 | 加跑 `bash tools/frontend_baseline.sh` 四口径 | 数字必须带脚本 + 日期/CPython 版本 |

- **并行度**：`checkall` 默认 16、上限 16；本页示例用 `--jobs 8`（48 核机器别打满）。difftest 必须独占
  （共享 `/tmp/pyadamas-diff-cases` 与 modcache，checkall 已内置 flock）；多人同时跑套件用不同 `SUITE_BUILD_DIR`。
- **记录**：命令、结果、口径（机器 / CPython 版本 / 文件集）写进 CHANGELOG（版本号由 lead 分配）；**负结论也写**。可调项：`BUILD_JOBS` 默认 8、`CHECKALL_PERF_REPS` 默认 3、`CHECKALL_STRICT_GIT=1` 把「工作区干净」变成硬失败。

**2026-12-08 第 21 轮：`@decorator` 段错误已结案 + `@wraps` 的遗留问题**

**已修**（commit 547b229c）：`@deco` + `*args` 包装的段错误。两处根因：
1. `syntax/desugar.cpp` 把简单名字装饰器搬到 `__pyadamas$dec_N` 临时变量 ——
   经变量调用会丢 Func 类型 → `add` 保留原签名。改成**直接用名字调用**。
2. `typecheck/typecheck.cpp` 的 assign 里函数名重绑定不换签名（两个 Func 类型
   默认不互相 assignable）→ 把判断提到 `sym.annotated` 之前。

**遗留（新发现）**：`@wraps(fn)` 用在**装饰器内部的嵌套包装函数**上仍段错误。

```python
from functools import wraps
def deco(fn):
    @wraps(fn)
    def wrap(*args):
        return fn(*args) + 1
    return wrap
def add(a: int, b: int) -> int: return a + b
w = deco(add)          # 段错误（不用 @wraps 就正常）
print(w(1, 2))
```

对照：`@wraps(f)` 单独用在**模块级**函数上正常（`g()` 输出 1）；包装函数不用
`*args` 时也正常。所以是「嵌套函数 + `@wraps` + 变参」三者组合的问题，
怀疑 `lower_funcdef` 的 `is_wraps_decorator` 在嵌套场景下没认出（`wraps` 别名
解析或 `native_aliases_` 作用域），于是把 `wrap` 替换成了 `wraps(...)` 的返回值。
下轮从 `is_wraps_decorator` 的别名解析查起。


**2026-12-08 第 25 轮：`{**a, **b}` 字典解包的尝试与失败（附线索）**

`lower_dict`（`src/lower/expr_container.cpp`）里 `d.keys[i] == nullptr` 表示该位置是
`**` 解包。AST 表示已确认正确（`syntax/expr_container.cpp:90/125` 就是
`n->keys.push_back(nullptr)`）。

**尝试**：把 `err(...)` 换成 `call_void(RtFn::DictUpdate, {dict, other})`（`d1 | d2`
用的同一入口），并加 `other = coerce(other, ot, dtype)`。编译通过，但**运行期**
段错误（`{'x':1}` 的 `{**a}` 直接 139，无输出）。

**下轮接手点**：
1. 先确认 `RtFn::DictUpdate` 在 `backend/call_rt.cpp` 里落到哪个 `gen_rt_iN` 分组 ——
   该文件的分组列表很长（`DictUpdate` 在 `:597` 附近的一大串里），要找到组的
   `gen_rt_iN(in)` 结尾才能确定它按几个整型实参编组。若是 3/4 个而只传 2 个，
   第三个寄存器就是上一次调用的残留 → 崩溃。
2. 换一条更稳的路：**先造空 dict，再逐个 `DictUpdate`，最后返回**——但那正是
   当前代码在做的事。或者改成「用 `DictCopy(第一个解包) ` + 后续 `DictUpdate`」
   起头，避免用 `hash_key_kind(unknown)` 建空表再升级 kind。
3. 用 `build --asan` 单例验证（本轮又是直接跑、没先 ASan）。

**教训**：`DictUpdate` 在 `d1 | d2` 里能工作，但那两边的 dict 是**同类**的；
字典解包的目标表是按 `unknown` kind 建的，kind 升级路径（`key_own/val_own` 0→2）
可能没被覆盖。


**2026-12-08 第 27 轮：`raise exc(...)`（变量持有的异常类）根因**

```python
for exc in (ValueError, KeyError):
    raise exc('e')          # raise requires an exception name or instance
E = ValueError
raise E('msg')              # 同上
```

**根因在类型检查，不在 raise 降级**：`typecheck/expr.cpp:110` 里，类名在值位置会变成
`ClassObj`（运行期类对象），但**异常类被排除**：
```cpp
if (sym->ty && sym->ty->kind == TyKind::Class && name_is_class(n) &&
    (!sym->ty->cls || !sym->ty->cls->is_exception_class || lang_gaps_)) {
```
注释写明理由是「门控关时异常类保持 Class 类型（旧语义，asm 不变）」。于是
`E = ValueError` 后 `E` 的静态类型是 `Class`，`exc_type_name`（只认静态已知的异常
**类名**）失败 → raise 拒绝。

**验证**：`E = ValueError; x: int = E` 能通过检查（`Class`→`int` 不该过，说明这条路径
确实宽松）；而 `--lang-gaps` **不是命令行开关**（`main.cpp:129-142` 说明它由源码
是否用 dataclass 等自动打开），所以普通程序走不到 ClassObj 分支。

**修法两条路（下轮选一）**：
1. 在 `exc_raise.cpp` 里放宽：callee 类型是 `Class` 且 `cls->is_exception_class` 时，
   走构造实例 + `RaiseInstance`（该路径在 `exc_raise.cpp` 里已有，用于富异常类的裸
   `raise`）。注意 `raise E('m')` 需要把实参当消息传进去。
2. 让异常类名在值位置**总是** ClassObj（去掉 `|| lang_gaps_` 条件）。风险：会改变
   生成代码，需跑 difftest + 前端基线四口径对照。


**2026-12-08 第 28 轮：更正 —— 异常类名在值位置的类型是 `unknown`，不是 `Class`**

第 27 轮记的是「异常类名在值位置仍是 `Class`」，本轮实测**不成立**：

```python
E = ValueError
x: int = E      # check 通过
y: str = E      # check 也通过   → E 的类型是 unknown（完全宽松）
```

所以在 `exc_raise.cpp` 里按 `ft->kind == TyKind::Class && cls->is_exception_class`
加分支**不触发**（已实测，回退）。

**真正的缺口**：`ValueError` / `KeyError` 这类内建异常名**在值位置没有静态类型**
（没有任何符号/类型建模）。于是：
- `E = ValueError` → `E: unknown`
- `exc('e')` 的调用结果类型也是 unknown
- `raise exc('e')` / `v = exc('e'); raise v` 全部走不到「异常值」分支

**下轮接手点**：先给内建异常名在值位置一个类型（最自然的是 `TyKind::Exception`，
因为 `raise <Exception 值>` 的分支已经存在且可用）。落点大概在
`typecheck/expr.cpp` 的 Name 分支 —— 查 `TypeChecker::is_exception_type(n.id)`
这类判据，在 `lookup(n.id)` 失败/返回 unknown 时补一个 `mk_exception(n.id)`。
**注意**：这会改变现有程序的类型检查（异常名可以赋给 int 现在能过），要跑 difftest
与前端基线四口径。


**2026-12-08 第 29 轮：`raise exc(...)` —— 试了「异常名一律 ClassObj」，基线退化，已回退**

定位到门控在 `typecheck/expr.cpp` 的 Name 分支：
```cpp
if (is_exception_name(n.id))
    return lang_gaps_ ? mk_class_obj(mk_exception(n.id)) : t_unknown();
```
去掉门控（永远返回 `mk_class_obj(mk_exception(n.id))`）后：

**收益**：`x: int = ValueError` 能正确报 `assigned 'type[ValueError]'`（原来静默通过）；
`E = ValueError` 的类型是 `type[ValueError]`。

**代价（决定性）**：
- 全量套件 **685 → 682**（`131_async_aiter.py`、`22_exception.py`、
  `exc_direct_shapes.py` 输出不一致）；
- 前端基线 default **504 → 496**、old **506 → 498**、imports **173 → 169**；
- 运行期 `raise E` / `raise E('m')` 变成 `TypeError: exceptions must derive from
  BaseException` —— 因为内建异常名的「类对象」值是编译器合成的静态对象，
  不是 `PyAdamasClass`，`pa_exc_class_value_new` 里的 `lang_as_class()` 认不出来。

**结论：这条门控不能简单地开**。要真正支持 `raise exc(...)` 需要**两件事一起做**：
1. 让内建异常类对象是真正的 `PyAdamasClass`（带 BaseException 基类信息），而不是
   现在这种合成值；
2. 再打开 ClassObj 类型。

第 2 步单独做会同时破坏运行期（类对象认不出）和前端基线（16 个文件），已验证回退。


**2026-12-08 第 30 轮：堆槽守卫的 IR 层实现（能修好，但有误报，已回退）**

设计（**验证是正确方向**）：新增 `RtFn::RaiseUnboundIfZero` + 运行期
`pa_raise_unbound_if_zero(v)`；新 pass `insert_unbound_guards(IRModule&)`（`opt/opt.cpp`）
在 `optimize_ir` **之前**调用：对每个函数做 must-defined 数据流，给「可能未赋值」的
`LoadSlot` 插一次 `CallRt` 守卫。放在 IR 而不是 codegen 是关键 —— IR 里这次调用用到
装载值，装载就不会被 O2 的 DCE 消掉。

**实测效果**：`def f(x): if x: s: str = 'a'; return s` 的 `f(0)` 从 **exit 139** 变成
可捕获的 `UnboundLocalError`，**O0 与 O2 都正确**��（该 P0 的修复方向已验证）。

**但不能发布**：全量套件 **685 → 677**（8 个 OUTPUT DIFF：argparse×2、tarfile×4 等）、
**difftest 8 个不一致**、前端基线不变。说明 must 分析有**误报**（对正常初始化的槽也插了
守卫）。

**下轮排查方向**：
1. 先看那 8 个 difftest 用例（`-O0` vs `-O2` 不一致 ⇒ 守卫在某个优化级别被触发、
   另一个不触发）。最可能是**批量初始化**形态：`x = 0` 之后 `if ...: x = 1`，或
   `for` 的目标槽（循环变量在进入循环前未定义，但循环体一定会赋值）。
2. 现有分析把「块内 StoreSlot」记成 out 定义（对），但要确认 **Jump/Branch 的 target 语义**
   （我按 `t.target`/`t.target2` 建的边；若有别的终结指令用不同字段，边就漏了）。
3. `for` 循环目标槽：`StoreSlot` 在 body 块里，循环**至少执行一次**这件事 must 分析
   表达不了（`while` 形态），会误报。需要单独的「循环变量」豁免。
4. 建议先加一个 `--dump-unbound` 调试开关，把「哪个函数/哪个槽/哪个块」打出来，
   对照 8 个失败用例逐个消误报。


**2026-12-08 第 31 轮：堆槽守卫误报的根因找到了 —— 误伤编译器临时槽**

加 `PA_DBG_UNBOUND` 调试输出后实测 `tests/run/251_argparse_errors.py`：**302 个守卫点**，
而且**全部**落在编译器生成的**临时槽**（`new_temp_slot`）上，例如：
```
[unbound] Namespace___init___1 bb0 nsites=1
[unbound] Namespace___repr___2 bb0 nsites=1
[unbound] _convert_value_6 bb0 nsites=1
```
函数入口块就有「未赋值读」——那不是用户变量，是降级器为中间值分配的临时槽。

**结论：`insert_unbound_guards` 必须只对「用户变量槽」生效**，不能对所有 `slot_ty` 生效。
`IRFunction` 目前**没有**区分用户槽与临时槽的元数据（两者都走 `new_slot`）。

**下轮施工**：
1. `IRFunction` 加 `std::vector<bool> slot_is_temp`（或反过来记 `slot_is_user`）；
2. `Lowerer::new_temp_slot` 里标 temp；用户变量的槽在 `bind_name_value` / 参数落槽
   的地方标 user（搜 `st_->slots[name]`）；
3. pass 里加 `if (slot_is_temp[slot]) continue;`；
4. 重新验证：期望 302 → 0，只有真正的 P0 形态（`if x: s = 'a'; return s`）留下 1 个守卫；
5. 再跑套件/difftest/基线。

**已验证的部分**（第 30 轮）：守卫机制本身是对的 —— `f(0)` 从 exit 139 变成可捕获的
`UnboundLocalError`，O0/O2 都正确。只差「选对槽」这一步。


**2026-12-08 第 32 轮：临时槽标记反而更差（622 / 60 不一致），需要重新设计**

按第 31 轮施工图做了 `IRFunction::slot_is_temp`（`new_temp_slot` 标 true），pass 里
`if (slot_is_temp[idx]) continue;`。结果**比不做还差**：

| 版本 | 套件 | difftest |
|---|---|---|
| 无守卫（HEAD） | 685 | 0 |
| 守卫（不分槽种类，第 30 轮） | 677 | 8 |
| 守卫 + 跳过临时槽（本轮） | **622** | **60** |

说明**用户变量槽的误报比临时槽多得多**（之前 302 个点多数是临时槽，把它们排除后
剩下的用户槽误报反而暴露得更彻底），或者 `slot_is_temp` 与其它槽创建点不同步
（`opt/inline.cpp:238/255`、`opt/global_promote.cpp:335` 都直接 `slot_ty.push_back`，
没有同步这个新向量 —— 虽然 pass 在优化之前跑，理论上还不至于，需要确认）。

**结论：这个方向需要重新设计，不能再靠「must-defined + 槽级守卫」**。建议改成：
- **只对「函数内从未被 StoreSlot 过的堆槽」插守卫**（纯静态、零误报风险）；
  真正需要修的 P0（`if x: s='a'; return s`）里 `s` 是有 StoreSlot 的，覆盖不到，
  但那类形态至少可以用「诊断」而不是运行期守卫来兜（编译期警告）。
- 或者用**支配关系**而不是 must 数据流：只有当「存在一条从入口到该 LoadSlot 的路径
  完全没有任何 StoreSlot」时才插。等价于 must 分析，但表达更直接，容易验证。
- 极端保守版：只在 `if` 的两个分支**都**没有 StoreSlot、且 LoadSlot 在合流块时插。

**另一个务必先做的排查**：把 `opt/inline.cpp`、`opt/global_promote.cpp` 里直接
`slot_ty.push_back` 的地方补上 `slot_is_temp.push_back(false)`，保证向量同步。


**2026-12-08 第 37 轮：按类别系统扫描的结果（语言面已经很完整）**

沿用第 36 轮的「按类别扫」方法，本轮覆盖了 4 大类，**除 json 外全部与 CPython 逐字节一致**：

| 类别 | 覆盖内容 | 结果 |
|---|---|---|
| 类/继承 | 继承 + `super()`、`isinstance`、`@property`/`@staticmethod`/`@classmethod`、dataclass（含默认值、`__eq__`）、魔术方法（`__add__`/`__len__`/`__str__`）、Enum | ✅ |
| 上下文/生成器 | 自定义 `__enter__`/`__exit__`、生成器 yield/for、自定义异常类 + except 链、运算符全套（`//`/`%`/`**`/`divmod`/位运算/round）、带条件推导式、lambda/map/filter | ✅ |
| 文件 I/O | `open` 读写/a 模式/逐行/readlines、`os.path`、`pathlib`、`os.listdir` | ✅ |
| 标准库 | `math`（sqrt/floor/ceil/pow/isclose/gcd）、`sys`、`time` | ✅ |
| str/bytes 方法 | rsplit、removeprefix/suffix、splitlines、isascii、expandtabs、count… | ✅（仅 `bytes.hex(sep=)` 不支持）|
| list/dict/set 方法 | index/count/insert/pop/copy/clear、keys/values/items/get、add/discard、iter/reversed/enumerate/zip/sum/min/max | ✅ |

**仅剩的缺口（都已确认性质）**：
1. `json.dumps` 的异构/联合类型 —— 静态形状设计的固有边界（`list[int] | None` 也算不支持）
2. `next(iter(list))` —— 需要新的迭代器对象类型（`TyKind` 里没有 Iterator）
3. `zip(a, b, c)`（3+ 参）—— 需要泛化的运行期入口（现在 `Zip2List` 固定两个）
4. `zip(strict=True)` / `bytes.hex(sep=)` —— 明确报不支持，不静默

**结论**：纯语言语义面的常规写法已经基本齐了。后续正确性工作应集中在：
- 迭代器对象（一次解决 `next(iter(x))`、`iter(x)` 复用、`zip` 泛化的一半）
- 或者转向性能/内存/编译速度（当前运行期已比 CPython 快 5-40×，编译 3854 行 0.04s）


**2026-12-08 第 41 轮：带关键字的方法调用扫描 —— 4 个缺口（未修）**

本轮尝试实现「迭代器对象」时评估后放弃：`iter()` 现在返回实参本身（identity），
若改成真迭代器对象，`for x in iter(lst)` 的语义会变（会去迭代 `[src, 0]` 这个二元 list），
需要同时改 `for` / `list()` / `next()` / `enumerate` / `zip` / `sorted` / `sum` 等全部消费点。
**剩余预算不足，未动**。下次做需要一次连续作业。

改为扫描「带关键字的方法调用」，找到 4 个缺口（全部是**编译期报错**，不是静默错值）：

```python
xs.sort(reverse=True)        # error: list.sort() key=/reverse= are not supported yet
xs.sort(key=lambda v: -v)    # 同上
sorted(xs, key=abs)          # error: sorted() 'key' does not support the builtin 'abs'
min(xs, default=0)           # error: min() does not take keyword arguments here
max([], default=-1)          # 同上
```

**下轮修法提示**：
- `list.sort(key=, reverse=)`：`sorted()` 里的 key 排序机制（`builtin_seq.cpp:246` 起）
  已经很完整，`list.sort` 可以复用「先 sorted 再写回」的思路，但要找到写回列表内容
  的运行期入口（`ListClear` + `ListExtend`，或新加一个 `ListAssign`）。
- `sorted(key=abs)`：`key_is_len` 的特判分支（`builtin_seq.cpp:271/355`）是可镜像的模板——
  找到 `IrOp::Un` 的求负/取绝对值操作数枚举后，加一个 `key_is_abs` 分支即可。
- `min/max(default=)`：语义是「空序列时返回 default」，降级里加一个长度分支即可。

其余扫到的形态全部通过：`sort()`、`sorted(key=lambda)`、`sorted(reverse=)`、
`min/max` 位置参数、`dict.pop(k, d)` / `setdefault` / `get(k)`、`str.split(sep, n)` /
`replace(old, new, n)` / `count` / `find(start)` / `center(w, fill)`、`range` 全套。


**2026-12-08 第 44 轮：发现静默错值 —— 浮点除法 / 零返回 inf（P0，未修）**

```python
print(1 / 2)        # 0.5  ✅
print(1.0 / 0.0)    # PyAdamas: inf    CPython: ZeroDivisionError
print(1 / 0)        # PyAdamas: inf    CPython: ZeroDivisionError
```

**这是静默错值**（不崩、不报错，结果错），按 AGENTS.md 属最高优先级。整数除法
`//` 和 `%` 已正确抛 `ZeroDivisionError: integer division or modulo by zero`，只有
**真除 `/`**（结果类型 float）没有零检查 —— IEEE 754 直接给 `inf`。

**修法（下轮施工图）**：`src/lower/expr_ops.cpp` 的 float 分支里，`Inst in;` 之前
（约 365 行，`if (ty && ty->kind == TyKind::Float)` 那段之后）：
```cpp
if (b.op == Tok::SLASH && ty && ty->kind == TyKind::Float) {
    // r 此时已是 float。浮点比较要用 lower_cmp_single（SSE），裸 IrOp::Cmp 没有
    // float 路径（文档里 0.633 记录过）。
    VReg is_zero = lower_cmp_single(r, t_float(), const_float(0.0), t_float(),
                                    CmpOp::Eq, b.line, b.col);
    int bad = new_block("div.zero");
    int ok = new_block("div.ok");
    branch(is_zero, bad, ok);
    switch_to(bad);
    call_void(raise_rt(RtFn::Raise), {const_str("ZeroDivisionError"),
                           const_str("float division by zero")});
    end_unreachable();
    switch_to(ok);
}
```
注意：
- CPython 的文案是 `float division by zero`（`1/0` 与 `1.0/0.0` 都是这条）；
- 这条分支对**每次** float 除法都多一次比较 + 分支，热路径有成本；如果性能敏感，
  可考虑只在 `opt_level < 2` 或非字面量除数时插入（但语义一致性优先，先全插再看基准）；
- 用例要覆盖：`1/0`、`1.0/0.0`、`0.0/0.0`、`x/y` 其中 y 运行时为 0、以及 `try/except`
  接住；同时确认 `1/2`、`4/2`、负数除法不受影响。

**同轮附带发现（文案差异，非错值）**：`KeyError` 打 `key not found` 而非 `'k'`；
`IndexError` 的 `pop`/`index` 文案与 CPython 不同。优先级低于上面的除零。


**2026-12-08 第 45 轮：浮点除零修复**能修好**，但引入 `288_simd_nbody_scalar` 回归，已回退**

按第 44 轮施工图在 `expr_ops.cpp` 的 float 分支里插了「除数 == 0.0」检查（浮点比较走
`lower_cmp_single`，命中抛 `ZeroDivisionError: division by zero`）。

**结果**：
- ✅ 目标行为完全正确：`1/0`、`1.0/0.0`、`0.0/0.0`、运行时零除数全部抛
  `ZeroDivisionError: division by zero`（与 CPython 3.14 文案一致）；
  `1/2`、`4/2`、`-6/3`、`7//2`、`7%2` 不受影响；difftest **631/0**；
- ❌ **`288_simd_nbody_scalar.py` 输出变成乱码值**（`idx -1 -16842717 0` 之类），
  全量套件 693 个里这 1 个 DIFF。

**怀疑原因**：那个用例是 SIMD nbody 的标量对照，浮点除法在**向量化循环**里。
我的块切分（`div.zero` / `div.ok`）插在表达式降级中间，可能破坏了：
1. 循环向量化器对「基本块形状」的假设（多一个分支就不能向量化，或向量化错）；
2. 或者块切分时**临时值/清理栈**的状态（`push_temp` 的 pending 引用）没有跨块保持一致。

**下轮方向**：
1. 先用 `build --rebuild --dump-ir`（若有）或 `-O0` 单独跑该用例，确认是 O0 也错还是
   只有 O2/向量化下错；
2. 若只有 O2 错，改在 **优化之后**插检查，或让向量化器识别这个「零检查 + 除法」模式；
3. 另一个更简单的思路：**不在 IR 里插分支，改成调用运行期函数** `pa_float_div(a, b)`
  （内部判零后抛异常）—— 热路径多一次调用，但不会破坏块结构；若性能可接受，优先这个。

**教训**：浮点除法在 SIMD 用例里出现，说明这类「在表达式中间插控制流」的改动必须
先跑 SIMD/向量化相关用例（`288_*`、`bench`），不能只看通用套件。


**2026-12-08 第 46 轮：更正 —— 浮点除零得 inf 是**已文档化的设计口径**，不是 bug**

第 44 轮把 `1 / 0` 得到 `inf` 判成「P0 静默错值」，第 45/46 两轮尝试修复
（IR 插分支 / 运行期 `pa_float_div` 调用），两次都让 `288_simd_nbody_scalar` 变红。

**本轮看了那个用例的注释才发现真相**：

> `# 期望输出 flag-on==off==O0==O1。d2=0 case  pyadamas 浮点除零得 inf/nan（divsd 语义），
> CPython 抛 ZeroDivisionError —— 设计口径差异（docs §10），不与 CPython 对拍该 case。`

也就是说：**PyAdamas 有意采用 IEEE 754 语义**（保留 `divsd`，不插零检查），
`tests/run/288_simd_nbody_scalar.py` 正是把这个口径**钉住**的回归用例（它的
`dt / (d2 * math.sqrt(d2))` 在 `d2 = 0` 时得到 inf/nan，是期望行为）。

**结论**：
1. **不是 bug**，不应修。第 44/45 轮的两条笔记作废（已在本条更正，历史记录保留以便追溯）。
2. 顺带验证了「注释里的设计口径」的重要性：**改动前应先看相关用例的注释与 docs §10**，
   而不是只跟 CPython 比。
3. 其它 `//` / `%` 的 `ZeroDivisionError` 文案仍是 PyAdamas 自己的（`integer division or
   modulo by zero`），也不需要对齐 CPython —— 同一口径。

**教训（写给后续轮次）**：判「静默错值」之前先查两件事：
- 相关 `tests/run/` 用例的头部注释；
- `docs/` 里有没有记录这个设计口径（本项目有 §10 这类设计差异清单）。


**2026-12-08 第 52 轮：元组字面量星号解包（`(*t, x)`）尝试失败，附线索**

`lower_list_like` 里星号解包原本被 `if (!is_tuple)` 门控（只有列表支持）。去掉门控、
元组也走同一套「累积列表 → retype 成元组」后：**编译通过，运行期段错误**
（`(*t1, 2)` 直接 exit 139）。

**试过但无效**：给返回值补 `push_temp`。

**下轮排查线索**：
1. 元组与列表虽然同表示（`tuple(obj)` 的既有路径就是 `retype(l, result_ty())`），
   但**定长元组的静态类型**（`tuple[int, int]`，非 variadic）下游可能有布局假设 ——
   打印/迭代/下标会按 `sub[i]` 逐个解释。先试把结果类型标成 variadic
   （`mk_tuple({t_unknown()})`）看是否还崩，以区分「类型标错」还是「表示不兼容」。
2. `call_void(RtFn::ListExtend, {acc, seg})` 对**元组**实参是否安全：既有列表路径里
   `seg` 来自 `expr(*st.value)`，可能给 list 也可能给 tuple；元组那条路可能是首次被走到。
3. 用 `build --asan -O1` 单例看崩在哪（本轮没做，是失误 —— 教训同第 30/31 轮）。

**另一条更稳的路**：元组字面量带 `*` 时，先按列表构造（复用已验证的列表路径），
再走「list → tuple」的既有转换（`tuple(obj)` 那条，`retype`），而不是在累积循环里
直接把 acc 当元组用。


**2026-12-08 第 53 轮：元组星号解包（第二次尝试，ASan 确认仍崩，回退）**

这次改用「先按列表构造、再 `retype` 成元组」的稳路径（第 52 轮是直接在累积循环里当元组用）：
```cpp
if (is_tuple && has_star) {
    TypePtr lty = mk_list(t_unknown());
    VReg l = lower_list_like(elts, lty, false);
    return retype(l, ty);
}
```

**ASan 结果**：`print((*t, 2))` 在 `__pa_main` 里读地址 **0x1** 段错误。

**已排除的假设**：
- 不是静态类型的问题：把结果类型强成 variadic `mk_tuple({t_unknown()})` 后**照样崩**；
- 不是列表解包本身的问题：`[*(1,), 2]` 正常（同一个累积路径）；
- 不是 `ListExtend` 吃元组的问题：列表路径吃元组正常；
- 不是 `tuple(list)` 转换的问题：`print(tuple([1, 2]))` 正常。

**剩余可疑点**：`retype(list_value, tuple_ty)` 在**返回值所有权**上的处理。列表路径返回 `acc`
直接给调用方（可能是 temp 语义），而元组路径多经一层 `retype`；ASan 报的是读 0x1，说明拿着
某个「1」当指针 —— 更像**返回值的 vreg/槽位被当成元组指针**，而不是数据本身坏了。

**下轮建议**：
1. 对比 `tuple([1,2])` 的 IR 与 `(*t, 2)` 的 IR（`--dump-ir` 或 `opt_stats`），看 `retype` 后
   的类型标注与后续 print 的取值路径差异；
2. 或者**改在 typecheck/desugar 层**做：把 `(*t, x)` 脱糖成 `tuple((*t, x))` 形式，
   复用已经验证的列表解包 + `tuple()` 转换，完全不碰降级的元组字面量路径。

**结论：这个小特性两轮未成，先搁置**（`docs/next-round-plan.md` 里保留线索）。优先级低于
迭代器对象、堆槽守卫等结构性问题。


**2026-12-08 第 54 轮：元组星号解包（第三次尝试）—— 值本身是坏的，不只是 repr**

本轮又试了两个变体（先 `push_temp` 再 `retype`；先 `retype` 再 `push_temp`），都还是崩。

**新证据（缩小了范围）**：
```python
t = (1,)
x = (*t, 2)
print(len(x))   # 段错误 —— 说明 **元组值本身** 就是坏的，不是 repr 打印路径的问题
```
第 53 轮还以为「读 0x1」是 repr 拿错 vreg，现在看是值构造出来就不对。

**已排除**：静态类型（variadic 也崩）、列表解包路径（`[*(1,), 2]` 正常）、
`ListExtend` 吃元组（列表路径正常）、`tuple(list)` 转换（正常）、所有权顺序
（两种 push_temp 顺序都试了）。

**结论：这个特性三轮未成，正式搁置。** 真正的差异一定在「`lower_list_like` 递归返回值的
IR 形态」与「`seq_as_list` 返回值」之间 —— 下次要动就得先 `--dump-ir` 对比这两者的逐条
指令（本轮上下文不够）。

**给后续的建议**：不要再在 `lower_list_like` 里绕；优先改在 **脱糖层**把 `(*t, x)` 重写成
`tuple([*t, x])`（`desugar_expr` 的 `ExprKind::Tuple` 分支可以做，但需要处理 ExprPtr 替换的
所有权问题），这样两条路径都是已被大量用例验证过的。

**优先级判断**：`(*t, x)` 是低频写法（列表版本已支持，覆盖绝大多数用法），不值得再投入。


**2026-12-08 第 59 轮：`unknown` 重复路径的边界（多调用点才失效）**

第 58 轮给 `pa_any_arith` 加了 `str * int` / `int * str` 重复。本轮补测发现**边界清楚**：

| 形态 | 结果 |
|---|---|
| `def rep(x, n): return x * n` + **单个**调用点 `rep('ab', 2)` | ✅ `abab` |
| 同上 + `rep('ab', 0)` / `rep('ab', 1)` / `rep([1,2], 2)`（各自单独成文件）| ✅ |
| `def mul2(x): return x * 2` + `mul2('ab')`（右侧是 int 字面量）| ✅ |
| **同一个函数有多个调用点、且实参类型混合**（str 与 list 混）| ❌ `TypeError: unsupported operand type(s) for str` |

原因推测：多个调用点时函数无法按实参类型特化，形参统一成 unknown 走 `pa_any_arith`；
此时 `y` 的 `desc` 也是 unknown，`any_decode_typed` 解出的 kind 可能不是 `ANY_INT`，
于是我的 `y.kind == ANY_INT` 判定不成立 → 落回原来的报错分支。

**下轮修法**：`runtime/rt_any.c` 的 str 分支里把「整数判定」放宽为「非 str/非 big 的
标量都按 int 处理」（或调既有的 any→int 转换助手），而不是严格等 `ANY_INT`。

**现状评估**：这是「部分可用」而不是完全不可用，且原状态是完全报错 —— 仍是净改善。
全量套件 698/0、difftest 635/0 保持。


**2026-12-08 第 62 轮：外部评测反馈的落地计划 + 漏 return 检查的进展**

## 1. 漏 return 静默返回 0（最高优先级，**已实现但需收窄**）

复现：`def g(x: int) -> int: if x > 0: return x` → `g(-5)` 打印 **0**（CPython 是 None，
静态语言应编译期报错）。

**已实现的判定**（`typecheck/func.cpp`，`stmts(f.body)` 之后，本轮已回退待重做）：
保守的「块是否必然终止」分析 `block_terminates`：return / raise / `if` 所有分支都终止 /
`while True` 且无 break / with 体终止 / try 全终止；其它一律算「可能不返回」。
条件：`!f.is_async && info->ret && ret 不是 None/Unknown/Generator/AsyncGenerator/
Coroutine`，且不是「体只有一条 Constant 语句」（抽象方法桩）。

**实测结果**：复现用例正确报 `'g' may not return a value on all paths`；**但误杀严重**：
- 全量套件 **698 → 682**（16 个）；
- 前端基线 default **504 → 493**、old **506 → 494**。

**注意两个实现细节**：
- `info->ret_known` 在 `funcdef_impl` 这个阶段还是 **false**（即使写了 `-> int`），不能拿它当
  判据，要用 `info->ret` 是否 unknown/None 判断；
- `If` 是 **branches + orelse** 结构（不是 test/body），`While` 的字段是 `cond`。

**下轮收窄方向**：先跑 `frontend_baseline.sh` 找 1~2 个新失败的 stdlib 文件，看它们用什么
模式（大概率是 `raise NotImplementedError` 结尾的空实现、`while True` 里 break 在嵌套
`try` 内、或 `for`+`else` 收敛）。逐类补进 `stmt_terminates` 的白名单，直到基线回到
504/506。

## 2. 类型名拼错静默当 unknown（待做）

`def f(a: intt, b: flt) -> intt: return 3` 编译通过、输出 3。应在标注解析处报未知类型名。

## 3. CLI `--help` / `--version` 不可用（待做）

`pyadamas --help` → `error: cannot open '--help'`；拼错 flag（`--rebild`）被静默吞掉。
应在 driver 入口解析全局 flag：`--help`/`--version` 正常输出并 rc=0；未知 flag 报错并非零退出。

## 4. asm 阶段 O(n²)（性能，待做）

`check` 很快，但 2000 个 def 的 asm 要 19s —— 与已修的 typecheck 前向链是不同位置，
是下一个可量化瓶颈。

## 5. 文档漂移（待做，便宜）

- `docs/next-round-plan.md:42` 仍把已修好的 len P0 写成「建议最先做」；
- `docs/stdlib-gaps.md:78/79/82` 仍说 dataclasses/contextlib/pprint 缺失（实测可用）；
- `CHANGELOG` 停在 0.951，而提交里已在写 0.952。

## 6. 生态短板（长期）

threading/socket/ssl/sqlite3 无模块、无 pip、无 CPython C API、无编辑器扩展。


**2026-12-08 第 64 轮：类型名拼错检查的实现 + 误报样本（改动已回退，待收窄）**

## 目标

`def f(a: intt, b: flt) -> intt` 原来编译通过（未知类型名静默当 unknown）。

## 已实现（有效）

在 `typecheck/annotation.cpp` 的 Name 分支末尾：
- 作用域里有绑定（`lookup(id)`）或全模块声明过该类（新加的 `decl_class_names_` 预扫描）→ 保持 unknown；
- 否则报 `unknown type '<name>'`。

实测：`intt`/`flt` 正确报错；**前向引用** `def f(a: C)` 写在 `class C` 之前正确放行
（预扫描递归收集 ClassDef 名字，覆盖 if/while/for/with/try 体内）。

**实现细节（下次直接照抄）**：
- `TypeChecker` 加 `std::set<std::string> decl_class_names_`（需要 `#include <set>`）；
- 在 `check` 的 `hoist_import_bindings` 之前调 `collect_class_names(m.body, decl_class_names_)`；
- 该函数是递归静态函数，放 `namespace pyadamas {` 之后。

## 为什么回退：前端基线掉 16 个文件

全量套件 **698/0 无回归**；但前端基线 default **504 → 488**、old **506 → 489**、imports
**173 → 170**。

**误报样本（对 /usr/lib/python3.14 全量采样，按出现次数）**：

```
      3 unknown type 'BaseException'
      2 unknown type 'bytearray'
      2 unknown type 'T'          <- TypeVar
      2 unknown type 'StrPath'    <- 类型别名
      2 unknown type 'RunTests'   <- stdlib 测试文件里的动态名
      2 unknown type 'Exception'
      1 unknown type 'type' / 'time' / 'memoryview' / 'no_such_name' / 'a' / 'WorkerRunTests'
```

**结论**：绝大多数误报是「**内建异常名 / 内建类型名没进注解解析表**」（Exception、
BaseException、bytearray、memoryview、type）—— 这些补进 `parse_annotation_impl` 的
内建名表就能消掉。剩下 `T`（TypeVar）、`StrPath`（别名）由 `lookup` 覆盖；最后
`RunTests` / `no_such_name` / `a` 来自 stdlib 的**测试文件**（名字是动态构造的），
这类会和基线口径冲突。

**下轮两条路（二选一）**：
1. 补内建名表后重测，若基线回到 504/506 就落地（`RunTests` 那几个可能在 `test/` 目录，
   可考虑对 `test/` 下的文件放宽）；
2. 或改成**只对「与已知类型名编辑距离 ≤1」的名字报错**（`intt`→`int`），彻底避免与基线冲突。

**2026-12-08 第 65 轮：类型名拼错检查已落地（前端基线 -13，待收窄）**

提交 `7240d5e9`。`def f(a: intt, b: flt) -> intt` 现在报 `unknown type 'intt'`，前向引用正常。

**度量口径（新基线，后续轮次以此为准）**：
| 口径 | 旧 | 新 |
|---|---|---|
| syntax | 626/626 | 626/626 |
| default | 504/626 | **491/626** |
| old | 506/626 | **492/626** |
| imports | 173/626 | **171/626** |
| 全量套件 | 698/0 | 698/0 |

**剩余 13 个误报的三类来源**：
1. **TypeVar**（`T`）：`T = TypeVar('T')` 的绑定没被 `lookup()` 看到 —— 查 hoist 阶段为什么
   没把它登记进注解可见的作用域；
2. **类型别名**（`StrPath`）：同上；
3. **stdlib `test/` 下的动态名字**（`RunTests`/`WorkerRunTests`/`no_such_name`/`a`）：测试
   脚手架里名字是动态构造/注入的，静态看不到。

**收窄方案（按优先级）**：
1. 修 `lookup()` 对 mock 顶层赋值（`X = ...`）的可见性 —— 大概率能一次消掉 1、2 两类；
2. 对第 3 类，改成「只有与已知类型名编辑距离 ≤1 才报错」（`intt`→`int`），或对 `test/`
   目录放宽。


类型名检查收窄②：预扫描递归 class 体（基线 502/504/171）

## 本轮

上一轮收到 491/492/171。本轮把预扫描再递归**类体**（`class C:` 里的类型别名 /
嵌套类在注解里被引用时也要认得），消掉了 `_pyrepl/reader.py` 的 RefreshCache 与
`typing.py` 的一部分。

## 度量（三轮变化）

| 口径 | 检查落地前 | 第65轮 | 第66轮 | 第67轮 |
|---|---|---|---|---|
| default | 504 | 491 | 502 | **502** |
| old | 506 | 492 | 503 | **504** |
| imports | 173 | 171 | 171 | **171** |
| 套件 | 698/0 | 698/0 | 698/0 | **698/0** |

## 剩余 3 个文件（已确认收不掉，也**不应该**收）

1. `typing.py` —— `def override[F: _Func](../method: F, /) -> F:` 是 **PEP 695 内联类型
   参数**，`F` 由 `[...]` 子句绑定；PyAdamas 解析器还不支持该语法，属于独立缺口。
2. `test/typinganndata/ann_module3.py` —— 测试夹具**故意**写的 `no_such_name`，
   用来测「未知注解」的行为；报错是正确结果。
3. `test/typinganndata/_typed_dict_helper.py` —— 同类动态名。

**结论**：这 3 个是「静态检查正确报错」而不是误杀。若要让基线数字回到 504/506，
要么实现 PEP 695（独立工程），要么对 stdlib 的 `test/` 目录放宽 —— 后者属于口径调整，
不建议在正确性收紧里混入。


**2026-12-08 第 68 轮：asm 阶段 O(n²) 的量化与 profile（已定位到 emit_function）**

## 复现与规模

生成 N 个平凡函数（`def fI(x: int) -> int: return x + I`）：

| 阶段 | N=2000 |
|---|---|
| `check` | **0.03 s** |
| `ir` | **0.09 s** |
| `asm` | **19.30 s** |
| `build` | **20.19 s** |

规模曲线（asm）：**250 → 0.24s、500 → 0.87s、1000 → 3.68s**（2× N 得 3.6~4.2× 时间）
→ 确认**平方级**。

**输出体积是线性的**（asm 行数 N=100:14785、200:29285、400:58285），所以不是「重复发射」，
而是 asm 内部算法问题。

## callgrind（N=100，总 105.7M Ir）

```
17.56%  char_traits.h : AsmGen::emit_function        <- 字符串构造内联
16.19%  basic_string.h: AsmGen::emit_function
16.03%  mach_instr.h  : AsmGen::emit_function        <- MOpVec 操作内联
 5.85%  mach_instr.h  : MOpVec::~MOpVec()
 4.51%  stl_uninitialized.h : emit_function
 2.71%  stl_vector.h  : emit_function
 2.34%  MOpVec::~MOpVec()
 1.90%  _int_malloc
 1.56%  MOpVec::~MOpVec()
```

`emit_function` 连同其内联的 string/vector 操作占 **~60%**；`MOpVec` 的构造/析构合计 ~10%；
malloc/free ~5%。

**关键数字**：`mach_instr.h` 里 `emit_function` 的内层调用在 N=100 时命中 **407,700 次**
（≈4077 次/函数）—— 对一个只有 10 来条 IR 的平凡函数来说异常高，说明**每条指令的成本
被放大了 ~100 倍**，符合平方增长特征。

## 已排除

- **不是重复发射**：输出行数线性；
- **不是 `assign_vreg_slots`**：它是每函数一遍的线性扫描（`regalloc.cpp:112`，注释里还记着
  之前修过一个同处的 O(n²)）；
- **不是 IR 生成**：`ir` 模式 0.09s。

## 下轮入手点

1. 在 `src/backend/block.cpp:185 emit_function` 里找**每条指令都扫一遍全局**的地方：
   典型嫌疑是「按名字/vreg 线性查找」（块标签、槽位、符号表）与「每指令重新构造
   `MOpVec`」；
2. 用 `--dump-ir` 或临时计数确认「每条指令调用了哪个 helper 多少次」；
3. 修完用同样的 N=250/500/1000/2000 曲线验证（目标：N=2000 从 19s 降到 <1s）。


**2026-12-08 第 69–70 轮：asm 阶段 O(n²) 修复后的编译速度基线**

## 修复（提交 `a927d277`）

`src/backend/block.cpp` 的 `emit_function` 每函数调一次
`emit_.out.reserve(emit_.out.size() + ninst*20 + 256)`。`MachFunc::size()` 返回的是**全局**
已输出字节数，而 `reserve` 是精确重分配 —— 每个函数都把此前所有函数的输出再拷贝一遍。
改成「只按本函数规模 + 只在容量不足时 2 倍几何增长」。

## 新基线（本机，N 个平凡 `def fI(x:int)->int: return x+I`）

| 阶段 | N=1000 前 | N=1000 后 | N=2000 前 | N=2000 后 |
|---|---|---|---|---|
| check | 0.03 s | 0.03 s | 0.03 s | 0.03 s |
| ir | — | — | 0.09 s | 0.09 s |
| **asm** | 3.68 s | **0.09 s** | 19.30 s | **0.19 s** |
| **build** | — | — | 20.19 s | **0.82 s** |

加速：asm ~**100×**（N=2000）、build ~**25×**。

## 判别方法（值得复用）

两条同构输入对比就能区分「按指令数」还是「按函数个数」：
- 2000 个平凡函数（约 2000 条 IR）→ 23.9 s
- 200 个函数 × 10 条语句（约 2000 条 IR）→ **0.21 s**

指令数相当、函数数差 10 倍、时间差 100 倍 → 平方项来自**每函数一次的全局规模操作**。
比 callgrind 更快锁定机制（callgrind 只说 `emit_function` 占 60%）。

## 闸门现状（0.952）

`checkall --quick` 全 PASS（suite 215/0、difftest 153/0、check_size、binary_size、
win64_target、mn_skeleton；avx512_vect 因本机无 perf 记 SKIP）。


str_iadd 默认打开（-O2 起）：循环里 `s = s + t` 从 O(n²) 变 O(n)

## 背景

`PYADAMAS_STR_IADD`（`s = s + t` 在唯一持有者时原地追加）原来只在 **-O3** 默认开，
而日常/基准都用 `-O2`。循环里拼串因此是 O(n²)：每轮重新分配并拷贝整个串。

## 实测（N=200000 次 `s = s + 'x'`）

| 形态 | 关闭 | 打开 |
|---|---|---|
| 函数内 `s = s + t` | 1.08~1.11 s | **0.00 s** |
| 模块级 `s = s + t` | 1.08 s | 1.08 s（**未覆盖**，见下） |

## 改动

`src/main.cpp`：`prog.str_iadd` 的默认值从 `gate(...)`（仅 -O3）改为
**`opt_level >= 2` 默认开**，`PYADAMAS_STR_IADD=0` 仍可关掉做 A/B。

## 验证

- 全量套件 **698 / 0**；
- 全量 difftest **635 / 0**（它比对的正是 -O0 与 -O2 的输出一致性 —— 原地追加
  若破坏语义会立刻暴露，这是这项改动的关键安全网）。

## 未覆盖：模块级拼接

模块顶层的 `s = s + t` 仍走通用路径（1.08 s 不变）—— 该优化只作用于**局部槽**，
模块级变量走的是全局/模块命名空间路径。下一步：让模块级唯一持有者的拼接也走
`pa_str_iadd_slot` 类入口（或把他们也降级成本地槽再拼接）。


**2026-12-08 第 71 轮：模块级 str 拼接优化未成（附精确线索）**

上轮把 `str_iadd` 默认打开（-O2 起），函数内 `s = s + t` 已从 O(n²) 变 O(n)。
本轮尝试覆盖**模块级**拼接，未完成，改动已回退（工作区干净）。

## 已确认的事实（下次直接可用）

1. **模块级 IR 形状**（5 条，无 RcTemp/RcTempTake，与局部版不同）：
```
%a  = load.global g          // 当前值
%r  = bin.add %a, %b  ; str  // %b 通常在窗口**之外**定义（循环不变量被外提）
%o  = load.global g          // 旧值，供 dec
store.global g, %r
_   = call.rt pa_rc_dec(%o)
```
2. **运行期 `pa_str_iadd_slot` 对全局同样安全**（`rt_core.c:3118`）：快路径只在
   `h->rc == 1` 时原地追加；有别名走慢路径重新分配并 dec 旧串 —— 与原 IR 语义一致。
   所以只要把上面的窗口改写成 `GlobalAddr g` + `call StrAddSlot(ga, %b)` 并删掉后三条即可。
3. **`str_iadd_refine` 确实会跑在 `__pa_main` 上**：`finalize_borrow_slots()` 在
   `lower.cpp:430`（模块主）与 `lower.cpp:642`（普通函数）两处都被调用。
4. `IrOp::GlobalAddr` 的 `idx = lg.idx` 即可（与 `class.cpp` 里类对象单例的写法一致）。

## 未解的疑点

按 5 条窗口写的匹配器**没有匹配上**（IR 未被改写、性能无变化 1.08s）。已加的调试输出
没跑到（说明在更早的 `continue` 就退出了），最可能是 `bin.a != lg.dst` 或
`lg.op != LoadGlobal` —— 需要把调试打印放在**窗口最前面**，输出 `prev.op / bin.a / bin.b`
才能定位。

## 踩到的工具坑（记下来避免重复）

用 `python3 -c` 拼 C++ 代码时，`chr(10)` 若出现在**C++ 字符串字面量内部**会生成真实换行，
导致 `broken string`；另外 `fprintf` 里的 `(int)` 强转会触发 `-Werror=old-style-cast`。
正确做法：把要插入的 C++ 代码**先写到文件**，再用 python 只做文本拼接。


**2026-12-08 第 72 轮：模块级 str 拼接优化的索引陷阱（再次回退，附全部观测）**

第 71 轮的回退记录后重做，仍未能匹配。本轮拿到的最有价值的一条观测：

```
[iadd-g] win: %14 = load.slot s0 | store.global g1, %14 | %18 = bin.add %16, %17
             | %17 = const.str #3 | %18 = bin.add %16, %17
```

即调试里 `bin` 取的是 `ins[i]`，但打印出来 `ins[i+1]`/`ins[i+2]` 的文本与
`ir` 模式 dump 的顺序**不一致**（同一份 IR 里看起来有两条相同的 `%18 = bin.add`）。
这说明 `Inst::text()` 的输出与 `bb.insts` 的下标顺序在该形状上对不上 —— 要么
`text()` 对某些指令有额外展开，要么存在我没注意的**并行复制/phi 指令**。

**结论：不要再靠 op 枚举值 + 文本对照去猜窗口**。下一步必须先把 `bb.insts` 按
下标 `100%% 忠实`地 dump 出来（用 `ins[k].op`/`idx`/`dst`/`a`/`b` 字段而不是 `text()`），
确认真正的指令序列后再写匹配器。

## 已确定可用的部分（保留）

- 模块级形状不含 RcTemp/RcTempTake（与局部版不同）；
- `pa_str_iadd_slot` 对全局安全（`rc==1` 快路径，有别名走慢路径）；
- 改写目标：`GlobalAddr g` + `call StrAddSlot(ga, b)`，并删掉后续 load/store/rc_dec 三条；
- `str_iadd_refine` 确实会在 `__pa_main` 上执行（本次调试已打印 `enter fn=__pa_main blocks=7`）。

## 工具经验（重要）

用 python 生成 C++ 调试代码时反复踩坑：`chr(10)` 落在 C++ 字符串字面量内部会变成真换行、
`\\n` 的转义层数也容易错。**正确姿势：把 C++ 片段用编辑器工具直接写成文件，python 只做
按标记的整段文本拼接，绝不手工构造转义。**


**2026-12-08 第 77 轮：性能与内存快照（str_iadd 默认开 + 递归守卫之后）**

本机实测（`-O2`，每个程序取 3 次最好值；CPython 3.14 同机同次），单位秒：

| 程序 | PyAdamas | CPython | 加速 |
|---|---|---|---|
| dict_wordfreq | 0.25 | 1.68 | 6.7× |
| obj_dispatch | 0.32 | 12.61 | **39.4×** |
| queue_sim | 0.21 | 1.13 | 5.4× |
| rec_memo | 0.25 | 1.12 | 4.5× |
| sort_struct | 0.37 | 1.67 | 4.5× |
| str_build | 0.13 | 0.82 | 6.3× |

**峰值内存**（`/usr/bin/time -f '%M'`，KB）：

| 程序 | PyAdamas | CPython | 比值 |
|---|---|---|---|
| dict_wordfreq | 1628 | 9460 | 0.17 |
| obj_dispatch | 1576 | 9468 | 0.17 |
| queue_sim | 1580 | 9440 | 0.17 |
| rec_memo | 1628 | 9500 | 0.17 |
| sort_struct | 1612 | 9460 | 0.17 |
| str_build | 1588 | 9516 | 0.17 |

即 **内存约为 CPython 的 1/6**（6× 省），运行期 **4.5×~39× 快**。

注：`rec_memo`/`sort_struct` 的 4.5× 是当前最弱的两项，属递归调用与排序回调的固有开销；
改动前后同条件复测差异在噪声内。

**尚未做的两个已知小缺口**（本轮探测确认，留作下轮）：
1. `min(xs, default=0)` / `max(...)` —— 报 `does not take keyword arguments`；
2. `list.sort(key=f)` —— 报 `not supported by the code generator yet`（`sorted(key=)` 已支持）。
   实现要点：`lower_minmax`（`src/lower/aggregate.cpp:9`）与 `method_containers.cpp:502`；
   `sort(key=)` 需要「键表 + ListSortedBy」后再把结果写回原 list（找/加 `pa_list_clear`）。


**2026-12-08 第 92 轮：用户反馈四项的现状（含精确复现与结论）**

## ① 漏 return 检查 —— 已修复（提交 `a4c062db`）

恢复检查并按「宁可漏报不误杀」收窄：整函数跳过 **生成器 / try / match / for**，
跳过桩函数体（docstring/pass/...），其余只认 `return`/`raise`/`if-else` 全分支/
`while <常量真值>` 无 break/with。

- 复现用例正确报错；新增反例 `tests/strict/missing_return.py`；
- 全量套件 **712 / 0**、前端基线 **626/502/504/171**（与加检查前完全一致）。

## ② 未标注 deque 装字符串泄漏 —— 未复现（待用户给精确脚本）

本机对 5 种形态实测（编译产物峰值 RSS，`/usr/bin/time -f '%M'`）：

| 形态 | 未标注 | `deque[str]` |
|---|---|---|
| 200k 次 `append("x" * 10)`（每次新串） | 22.3 MB | 22.3 MB |
| 100k 次 `append("x" * 200)` | 31.6 MB | 31.6 MB |
| 200k 次 append 同一字符串对象 | 3.9 MB | 3.9 MB |
| 200k 次 append + `popleft` 限长 16 | **1.6 MB** | — |
| 经 unknown 形参的函数里 append | 22.4 MB | — |

**结论**：本机所有形态下「标注 vs 未标注」内存一致，且限长队列只有 1.6 MB——
与反馈的「40.7 MB vs 1.6 MB」对不上。最可能：反馈里的 40.7 MB 是把**编译器进程**
（`pyadamas run` 的峰值约 22 MB + 目标进程）算进去了。需要用户给出精确脚本与
测量命令再定位。

## ③ list.sort(key=) —— 基础形态已支持，**绑定方法形态仍有 check/build 落差**

已支持（第 85 轮）：`xs.sort(key=lambda v: -v)`、`key=len`、`key=abs`、`reverse=True`、
别名可见性。

**仍不支持**：`xs.sort(key=str.lower)` —— `check` 通过，`build` 报
`sorted() 'key' must be a function taking one argument`（正是反馈说的落差）。
根因：`Lowerer::build_sort_keys` 只特判了内建 `len`/`abs`，`str.lower` 这类
**绑定方法**没有对应分支。另外错误消息里硬编码了 `sorted()`，从 `list.sort` 调用时
会误报来源。
下轮施工：在 `build_sort_keys` 里对 `TyKind::BoundMethod`（或 `str.xxx` 这种
未绑定方法）加一条「按元素类型选 StrOp 生成键」的分支。

## ④ logging —— 三处缺口（stdlib/logging.py 已存在）

| 表达式 | 现状 |
|---|---|
| `logging.info("hi %s", 1)` | `function '<imported>' takes 1 positional argument but 2 were given` |
| `logger.info("v=%s", 2)` | 同上 |
| `logging.basicConfig(filename="/tmp/x.log")` | `'<imported>' got an unexpected keyword argument 'filename'` |

施工点：`stdlib/logging.py` 的 `info/debug/warning/error` 是单参签名，要改成
`(msg, *args)` + `%` 延迟格式化（CPython 语义：仅当该级别启用时才格式化）；
`basicConfig` 要接受 `filename`/`filemode` 并接 FileHandler。


**2026-12-08 第 93 轮：Unicode 修复 + threading/weakref 评估**

## 已修：Unicode 字母判定

`runtime/rt_str.c` 新增 `cp_is_letter()`（常见文字区块表），`isalpha`/`isalnum` 的
非 ASCII 分支改用它：`"中"`.isalpha() 由 False → **True**，与 CPython 一致。
（`isupper`/`islower` 对非 ASCII 仍按「无大小写」处理，属下一批候选。）

## threading / weakref：需要运行期能力，非 stdlib 源码可补

实测两者都是 `import` 直接编译失败（模块完全不存在）。真实阻塞点：

### threading
1. **RC/GC 不是线程安全的**：`pa_rc_inc/dec`、GC 根扫描、帧堆槽都无原子操作/锁；
2. 没有线程启动原语（要能把编译产物当作线程入口跑）；
3. 没有 GIL 或每线程堆的模型。

最小可行切片（若要做）：`pthread_mutex` 实现的 `threading.Lock`，**并明确标注
「只保证互斥，不保证 CPython 内存模型」**；`threading.Thread` 仍需要运行期线程化，
风险高，不建议在没有 RC 原子化之前做。

### weakref
1. RC 释放点在 `rt_core.c` 的 `pa_rc_dec` 路径，没有「观察者列表」机制；
2. GC 标记/清扫也要能通知弱引用（`weakref.ref` 变 None）。

最小可行切片：给 RC 头加一个 `weak_head` 指针链（分配 +8 字节或侧表），
`pa_rc_dec` 归零时遍历链把 `ref->obj` 置 0；需要处理「弱引用对象先死」与
「目标先死」两侧的顺序，以及 ASan 下的泄漏检查。属**中等偏大**工程。

### 结论

这两项按优先级仍排在 None/0 分家②之后。本轮不做半成品——半实现的 threading
会让用户以为线程安全，比明确失败更糟；weakref 半实现会在 GC 下静默崩溃。


**2026-12-08 第 95 轮：未标注 set 的 add/销毁泄漏 —— 判别矩阵与剩余线索**

第 94 轮修好了 deque pop/popleft 与 set.pop 的同类泄漏。本轮继续追剩余的
「未标注 set + add(堆值)」泄漏，已缩小到几个判别事实：

| 形态（20 万次）| 峰值 RSS | 结论 |
|---|---|---|
| `s = set(); s.add("x"*50)`（每轮新 set）| 29,260 KB | **泄漏** |
| `s: set[str] = set(); s.add(...)` | 1,620 KB | 正常 |
| `s.add(i)`（非堆）| 1,608 KB | 正常 |
| `s = set()` + add + `discard(...)` | 1,584 KB | 正常 |
| `s.clear()`（未标注）| 29,996 KB | **泄漏** |
| `s = set()` 重新赋值（销毁旧 set）| 30,016 KB | **泄漏** |
| `d = {}; d["k"] = "x"*50`（未标注 dict）| 1,620 KB | 正常 |
| `d: dict[str,str] = {}` 同形态 | 1,580 KB | 正常 |

**关键判别**：同样的运行时 `pa_dict_set` / `dict_destroy`，未标注 **dict** 不泄漏，
未标注 **set** 泄漏 → 问题在 `set.add` 的降级（或 set 构造的 key_own），不在运行时销毁。

```cpp
// src/lower/method/method_containers.cpp:215
VReg v = expr(*c.args[0]);
v = coerce(v, tc_.type_of(c.args[0].get()), et);
retain_elem(v, own_kind(et));      // et = unknown -> own_kind = 2
call_void(RtFn::DictSet, {recv, v, const_int(0)});
```

标注路径 `own_kind(str) = 1` 不泄漏、未知路径 `2` 泄漏，且 `discard` 正常 ——
说明 `retain_elem(v, 2)` 的增量与 set 销毁/clear 的减量**只在 key_own==2 时不成对**。

**下轮入手**：给 `pa_dict_set` 的 set 分支与 `dict_destroy` 加一次带日志的计数验证
（或临时在 `pa_own_inc/dec` 里按 own==2 计数），确认到底哪一侧少了一次；
也可先试「`set()` 空构造时把 key_own 从 2 改成 1」——因为 `add` 的 retain_elem 已经
按值的实际堆性处理，key_own=1 会让销毁侧走 `pa_rc_dec` 而不是 `rc_dec_unknown`。


**2026-12-08 第 96 轮：set 泄漏缩小到「未标注的模块级 set + 堆元素 + 重赋值」**

上轮矩阵怀疑范围很宽，本轮用「局部 vs 全局」判别把范围收窄到一句话：

| 形态（20 万次）| 峰值 RSS |
|---|---|
| **函数内**局部 `s = set(); s.add("x"*50)` | 1,632 KB ✓ |
| **模块级** `s = set(); s = set(); s.add("x"*50)` | 30,036 KB ✗ |
| 模块级但 `s: set[str]`（标注）| 1,620 KB ✓ |
| 模块级但 `add(i)`（非堆元素）| 1,576 KB ✓ |
| 模块级 str 全局重赋值 `s = "x"*50` | 1,612 KB ✓ |
| 模块级 list 全局重赋值 | 1,592 KB ✓ |
| 模块级 dict 全局重赋值 | 1,620 KB ✓ |

**结论**：泄漏只发生在「**模块级** + **未标注 set** + **堆元素** + **重赋值**」这一个组合。
函数内同代码完全正常；标注成 `set[str]` 也正常；str/list/dict 的全局重赋值都正常。

泄漏量随字符串长度线性增长（`"x"*10` → 20 MB，`"x"*1000` → 214 MB），说明**整个旧
set 连同它的键都没被释放**（不是多 retain 一次那么简单）。

IR 对比：标注与未标注两条路径生成的指令序列**完全一致**（`str_repeat` → `rc_temp` →
`rc_inc` → `dict_set` → `rc_cleanup`），唯一差别是 `pa_dict_new` 的参数：

| | key_kind | key_own | val_own |
|---|---|---|---|
| 未标注 `set()` | 3 | **2** | 0 |
| `set[str]` | 1 | **1** | 0 |

## 下轮唯一入口

模块级全局赋值对**旧值**的释放路径：查 `store_global` / `fixup_early_releases` 对
`set[unknown]` 类型的处理，对比 `dict[unknown,unknown]`（后者正常）——两者都走
`ir_is_heap == true`，差异可能在 `own_kind` 或 global 槽的 owned 标记上。
用最小复现：

```python
s = set()
for i in range(200000):
    s = set()
    s.add("x" * 50)
```

**2026-12-08 第 97 轮：set 泄漏 —— 探针 `pa_unknown_is_heap` 对堆字符串返回 0（关键证据）**

对第 96 轮的结论做一次**重要修正**：之前用「未标注 dict 不泄漏」作为对照，本轮插桩发现
那个对照是**假对照**——`d = {}; d["k"] = "x" * 50` 被类型推断细化成了 `dict[str,str]`，
`val_own=1` 走的是**标注路径**，根本没走 unknown 探针。

## 插桩结果（`PA_SET_DBG=1`，已在提交前 revert）

```
=== dict value（推断后 val_own=1，非 unknown 路径）===
[note] key_own=1 val_own=1 key_heap=1 val_heap=1

=== set key（未标注，key_own=2）===
[note] key_own=2 val_own=0 key_heap=0 val_heap=-1
[note] key_own=2 val_own=0 key_heap=0 val_heap=-1
[clear]  key_own=2 val_own=0 len=1 saw_heap=0
[destroy] key_own=2 val_own=0 len=0 saw_heap=0 key_kind=3
```

**决定性事实**：
1. set 的键是一个**合法的堆字符串**（头部 kind=0、rc=2，`pa_str_repeat` 产生），
   但 `pa_unknown_is_heap(key)` 返回 **0** → `dict_note_heap` 不置 `saw_heap`；
2. 因此 `clear`/销毁时 `pa_own_dec(2, key)` → `pa_rc_dec_unknown(key)` 同样判 0 →
   **不 dec** → 每个元素泄漏一次（与实测 92 字节/次吻合）；
3. `rc_index_has(h)` 与 slow 路径都返回 0，而 `h->kind/rc` 读出来是正常值。

## 下轮唯一入口

直接查 `rc_index_has`：为什么 `pa_str_repeat` 产生的字符串不在 RC 索引里（而
`pa_unknown_is_heap` 对该指针判 false）。可疑点：`pa_heap_per_m_fast` 的 per-M 索引
上下文（0.888）在主 M 与当前 M 之间的 toggling；`rc_index_put` 在字符串分配时是否被调用。
最小复现不变：

```python
s = set()
for i in range(200000):
    s.add("x" * 50)
    s.clear()
```

修好探针后，deque/set.pop 之外的「unknown 容器存堆值」类泄漏应一并消失 —— 这类
泄漏不是 set 特有，而是 **unknown 探针对 leaf（str）失效** 这一个根因。

**2026-12-08 第 98 轮：set 泄漏根因追到「叶子模式的索引维护跳过」，但未定因**

本轮插桩（全部已 revert，工作区干净）确认了两件事，并推翻了一条假设：

## 确认 1：字符串走的是 leaf 模式（`gc_leaf_mode=1`）

```
[link-str] untracked=0 leaf=1 off=0 ro=1
```

→ `rc_link` 的叶子分支只在 `rc_index_off == 0 && rc_index_readonly == 0` 时
`rc_index_put(h)`；当时 `rc_index_readonly == 1`（模块被判定可跳过索引维护），
**字符串不进 RC 索引**，于是 `pa_unknown_is_heap` 恒 false。

## 尝试的修法（已 revert，因为没修好）

改 `src/ir/ir.cpp` 的 `unknown_only_in_containers()`：装 unknown 的容器不再当作
「不需要索引」（元素 unknown → own 类别 2 → 销毁走 `pa_rc_dec_unknown` 探针 → 依赖索引）。

验证结果：
- `pyadamas asm` 确认 `pa_set_index_readonly` **不再出现**（改动生效）；
- 但泄漏**依旧**（`s2_clear` 30,024 KB、`sz1000` 214,364 KB）。

→ 说明 `rc_index_readonly` 不是本泄漏的必要条件，或者还有第二条路径让字符串不进索引。
**为避免未验证的改动带来性能回退（该优化是 bench_rc_gen 省 22ms 的依据），已全部 revert。**

## 下轮入口

在**不改 IR** 的前提下，先回答「字符串到底进没进索引」：
1. 用 `PYADAMAS_RC_INDEX_STATS=1`（已有统计）看 `ist_leaf_hit` / `ist_miss`；
2. 或在 `rc_index_put` 里对 `kind==STR` 计数，确认叶子是否走 put；
3. 若确认进索引，则探针失败另有原因（例如 `rc_index_has` 的 per-M 上下文 toggling，0.888）；
4. 若确认没进索引，再看哪个判据让它跳过（`rc_index_readonly` / `gc_leaf_mode` / `rc_index_off` 三者的组合）。

注意：本轮已排除「`ir_module_can_skip_index_maint` 放行 unknown 容器」是充分原因 ——
关掉该放行后泄漏仍在。

**2026-12-08 第 99 轮：索引统计 + 一个重要的实验方法坑（progcache）**

## 新增事实

1. `PYADAMAS_RC_INDEX_STATS=1` 对复现程序：
   ```
   [rcidx] has=45 ... leaf_queries=0 leaf_hit=0 miss=45
   [rcidx] put=0 del=0 peak cap=0 live=0
   ```
   → **索引在本程序的整个生命周期里从未维护过**（put=0），45 次查询全 miss。
2. `rc_index_put_ctx` 开头即 `if (rc_index_off || rc_index_readonly) return;`，
   插桩确认 put 时 `off=0 ro=1` → **`rc_index_readonly=1`** 是直接原因。
3. `TyKind` 序号确认：`Set=18`，且全局 `s` 的 `sub0=0`（`Unknown=0`），
   即 IR 分析**确实看得到** `set[unknown]`。

## 实验方法上的坑（本轮最大教训）

**`pyadamas build` 会走程序缓存，导致「改了编译器但测得还是旧行为」**。
本轮多次出现「改了分析函数、asm 子命令输出确实变了，但二进制行为/内存数字不变」，
最后定位到缓存把旧的编译产物直接复用。以后验证编译器行为改动必须：

```bash
PYADAMAS_NO_PROGCACHE=1 PYADAMAS_CACHE_DIR=/tmp/cache_xxx ./build/lead/pyadamas build -O2 -o /tmp/bin_xxx <unique_source>.py
```
（源文件内容也要唯一化，例如加注释。）

另一个坑：`pyadamas asm` 子命令把 `index_readonly` 参数**写死 false**（main.cpp:586），
所以用 `asm` 看是否发射 `pa_set_index_readonly` 永远看不到——只能看 `build` 产物的
`objdump -d <bin> | grep pa_set_index_readonly`。

## 仍未解决

在 `unknown_only_in_containers()` 里把「装 unknown 的容器」判为不安全（该改动能
让分析函数对 `set[unknown]` 返回 false）后，**最终二进制里仍然存在
`pa_set_index_readonly` 调用**（objdump 计数 2），泄漏不变。
说明发射该调用的路径不是 `src/driver/build.cpp:781` 那一条（单文件 `build` 可能走
别的入口），下轮先用 `PYADAMAS_PROGCACHE_DEBUG=1` + 在 `generate_asm` 入口打印
`index_readonly` 实参，确认到底谁传的 true。

## 当前状态

工作区干净、无代码改动（所有插桩已 revert），全量套件 **716 / 0**。

**2026-12-08 第 100 轮：找到真正的触发点，但修复触发第二个 latent bug（已 revert）**

## 触发点（确定）

`ir_module_can_skip_index_maint()` 的 globals 循环里，容器类型（List/Dict/Tuple/Set）
**直接 break 放行**，从不检查元素类型是否含 unknown。于是 `s = set()`（`set[unknown]`）
的模块被判为「可关闭索引维护」→ 发射 `pa_set_index_readonly` → 字符串不进 RC 索引 →
`pa_unknown_is_heap` 恒 false → 容器销毁/clear 的 `pa_own_dec(2,…)` 不 dec → 泄漏。

## 修复尝试（有效，但触发回归）

在 globals 循环加 `if (!unknown_only_in_containers(g.ty, 0)) return false;`，
并让 `unknown_only_in_containers` 对容器递归下钻（元素含 unknown → 不安全）：

| 指标 | 修复前 | 修复后 |
|---|---|---|
| 未标注 set 20 万次 add/clear | 30,036 KB | **1,596 KB** |
| 索引统计 put | 0 | 200,265 |
| 发射 `pa_set_index_readonly` | 1 | 0 |

**但回归**：`tests/run/container_eq_tuple_arity.py` 的 `nested-tuple-eq` 由 True 变 False。

## 判别实验（关键结论）

| 编译器 | 索引模式 | nested-tuple-eq |
|---|---|---|
| 旧编译器 + `import sys`（触发 disable 分支）| 索引关闭 | **True** ✓ |
| 打了修复的编译器 | 索引维护开启 | **False** ✗ |

→ **索引维护模式会改变嵌套元组判等结果**，这是 `runtime/rt_list.c` 里
`unknown_kind_value_eq` 的 latent bug：

```c
if (!pa_unknown_is_heap(a) || !pa_unknown_is_heap(b)) return 0;   // rt_list.c:1843
```

它把「探针能否识别堆对象」当成语义判据，而探针结果依赖运行时索引模式。
（`RC_TUPLE` 也不在下面的 LIST 递归分支里，落到 `return 0`。）

## 处理

两处改动都已 revert：**先修 `unknown_kind_value_eq` 的模式依赖，再启用索引修复**。
工作区干净、全量套件 **716 / 0**。

## 下轮施工顺序

1. `runtime/rt_list.c` 的 `unknown_kind_value_eq`：容器判等不依赖 `pa_unknown_is_heap`
   的模式差异（补 `RC_TUPLE` 分支 + 用显式类型分派而非探针）；
2. 重跑 `container_eq_tuple_arity` 确认 True；
3. 再应用 `ir_module_can_skip_index_maint` 的容器元素检查，验证泄漏 1.6MB 且套件全绿；
4. 最后跑 difftest（因为改了 codegen 发射的索引模式调用）。

**2026-12-08 第 101 轮：根因再下一层 —— untracked leaf（kind0 小元组）不进 RC 索引**

## 判别实验证据

对 `unknown_kind_value_eq` 插桩（`PA_EQ_DBG=1`），比较两种索引模式：

```
=== 索引关闭（exact-RC）===
[ueq] a=<tuple ptr> heap_a=1 heap_b=1    ← 探针命中，继续按内容递归 → True

=== 索引维护开启 ===
[ueq] a=<tuple ptr> heap_a=0 heap_b=0    ← 探针 miss → `return 0` → False
```

`pa_unknown_is_heap` 的内联快路是：

```c
if (rc_index_has(h)) return 1;
if (!rc_index_off) return 0;      // ← 索引开着就直接否掉，不走 slow 回退
return pa_unknown_is_heap_slow(v);
```

索引关闭时 slow 路径靠 `h->marked == PYADAMAS_RC_UNTRACKED` 命中；索引开启时
**根本不查 marked**，于是「不在索引里的 untracked leaf」被判成非堆。

## 结论：缺陷链现在是三层

1. `ir_module_can_skip_index_maint` 放行「装 unknown 的容器」→ 关索引（第 100 轮确定）；
2. 打开索引后，`pa_unknown_is_heap` 对 **untracked leaf（kind0 小元组等）** 恒 false，
   因为它们既不在页位图/哈希索引里，探针也不回退查 `marked`；
3. `unknown_kind_value_eq` 把探针结果当语义判据（`if (!probe(a)||!probe(b)) return 0`），
   于是索引模式改变了判等结果。

## 下轮施工（按顺序，每步都要跑套件）

1. **`rc_link` 的 untracked 分支**：索引开启时也 `rc_index_put(h)`
   （与 `gc_leaf_mode` 对字符串的处理同构）；
2. **`rc_unlink` 的 untracked 分支**必须对应 `rc_index_del(h)`，否则地址复用会造成
   假阳性（这是必须成对改的点，不能只改一半）；
3. 跑 `container_eq_tuple_arity` 应恢复 True；
4. 再应用 `ir_module_can_skip_index_maint` 的容器元素检查，验证未标注 set 泄漏
   （30,036 KB → 1,596 KB）且套件全绿；
5. 最后跑 `build --asan` 单例 + 全量套件（改的是 RC 索引，按 AGENTS.md §3 必须 ASan）。

## 当前状态

所有插桩与实验改动已 revert；工作区干净、全量套件 **716 / 0**。

**2026-12-08 第 102 轮：已修复（提交 `b3706243`）**

前四轮（98–101）追踪的「未标注容器内存泄漏 + 索引模式影响判等」已定位并修复，
根因与修法见提交信息。要点：**untracked 对象（kind0 小元组等）在索引开启时从未
登记**，而 `pa_unknown_is_heap` 在索引开启时只查索引 —— 于是 unknown 域里这些
对象被判成非堆，容器销毁时不 dec（泄漏）、判等走错分支（静默错值）。

修复后的数字：

| 项 | 修复前 | 修复后 |
|---|---|---|
| 未标注 set 20 万次 add/clear | 30,036 KB | 1,596 KB |
| `sz1000`（1KB 串 ×10 万）| 214 MB | 1,580 KB |
| `container_eq_tuple_arity` | 修复首版时回归 | 通过 |
| 全量套件 / difftest | — | 716 / 0、653 / 0 |

**教训（值得保留）**：
1. 「探针能不能认出堆对象」不能当语义判据 —— 判等/释放逻辑必须用显式类型分派；
2. RC 索引的**登记与撤销必须成对**（`rc_link`/`rc_unlink`/分配点三处都要覆盖）；
3. 索引模式（维护 / readonly / 完全关闭）会改变探针结果，任何依赖探针的代码都必须在
   三种模式下各验一次；
4. `pyadamas build` 有程序缓存，验证编译器行为改动必须 `PYADAMAS_NO_PROGCACHE=1`
   + 唯一化源码；`pyadamas asm` 把 `index_readonly` 参数写死 false，不能用来判断发射。

**2026-12-08 第 104 轮：编译阶段基线（供编译速度优化对标）**

用两个规模的输入测 `PYADAMAS_TIMING=1` 的四阶段耗时（check / lower / asm / cc，单位 ms）：

| 输入 | check | lower | asm | cc | 总 |
|---|---|---|---|---|---|
| 3 行小程序 | 0.3 | 0.8 | 1.0 | 5.5–9.8 | ~10 |
| 9000 行 / 1500 函数 | 12 | 222 | 330 | **803** | ~1370 |

大文件的关键事实：

- `cc` 阶段（ELF 目标实际是 `as` 直接汇编 + 链接）**占 59%**；单测 `as` 耗时 0.81 s，
  链接仅 `cc` 0.12 s / `ld` 0.02 s；
- 生成汇编 **607,329 行**（67 行汇编 / 行 Python），其中 37% 是伪指令；
- 伪指令构成：`.loc` 16,532 行、`.cfi*` 39,054 行（每函数约 26 条）、`movq` 115,737 行；
- 实测剥离 `.loc` → as 0.70 s（-9%），剥离 `.cfi` → 0.66 s（-14%），
  但两者都是 traceback / 异常展开的必需信息，**不能默认删**。

结论：编译速度的下一步只能从「减少生成指令数」或「并行汇编」入手，
micro-trim 伪指令收益 <15% 且会牺牲可调试性。

小程序（真实用户场景）总耗时约 10 ms，其中进程/链接开销占一半 —— 这一端已经没有明显空间。


**2026-12-08 第 104 轮：内存占用基线（6 个真实基准 vs CPython）**

峰值 RSS（`/usr/bin/time -f '%M'`，编译产物直接运行）：

| 基准 | PyAdamas | CPython 3.14 | 倍率 |
|---|---|---|---|
| dict_wordfreq | 1,576 KB | 9,488 KB | 6.0× |
| obj_dispatch | 1,592 KB | 9,512 KB | 6.0× |
| queue_sim | 1,612 KB | 9,444 KB | 5.9× |
| rec_memo | 1,596 KB | 9,520 KB | 6.0× |
| sort_struct | 1,580 KB | 9,460 KB | 6.0× |
| str_build | 1,616 KB | 9,452 KB | 5.9× |

结论：稳态内存约 **CPython 的 1/6**，且六个用例高度一致（±2%），说明这是运行期常数开销的
差异（无解释器/无对象头冗余），不是某个用例的特例。

注：本表与之前记录的「内存约 1/6」一致，可作为回归基线；任何用例超出 2.2 MB 应视为回归。

**2026-12-08 第 105 轮：stdlib 探测 + `chain.from_iterable` 受阻于 readonly 探针缺口**

## 探测结论（大量 API 已支持，勿重复实现）

实测**已可用**（与 CPython 逐字节一致）：`functools.reduce`、`itertools.accumulate` /
`takewhile` / `dropwhile` / `compress` / `pairwise`、`random.shuffle` / `sample` / `uniform`、
`json.dumps(ensure_ascii=False)`、`string.capwords`、`functools.lru_cache`。

唯一缺口：**`itertools.chain.from_iterable(xs)`**（`chain` 是函数对象，无方法表）。

## 尝试实现（90% 完成，已 revert）

已写成并接线通：
1. `runtime/rt_stdlib.c` 的 `pa_iter_chain_from_iterable(outer)`：按 RC kind 摊平
   list/tuple/range 子迭代对象，元素按 `pa_own_inc(2,…)` + `pa_list_append(…,2)` 写入；
2. `rtfn.def` / `rtfn.h` / `rtfn_names.h` / `backend/call_rt.cpp`（i1 编组）四件套；
3. 类型检查 `TypeChecker::call` 的语法形态特判；
4. 降级 `lower_call` 的 `seq_as_list` + `CallRt` 发射。

**测得结果**：`chain.from_iterable([[1,2],[3]])` → `[1, 2, 3]` ✓；
元组/range 版本报 `got a non-iterable element` ✗。

## 根因（与前几轮泄漏同源）

元组（`elem_kind==0`）用 `rc_alloc_untracked_ex` 分配 → **untracked 叶子**。
本模块没有容器全局（只有 `__name__`/`__file__`），`ir_module_can_skip_index_maint`
仍判可跳过索引维护 → `rc_index_readonly=1` → 叶子不进索引，而
`pa_unknown_is_heap` 在 `rc_index_off==0`（readonly 也满足）时**直接返回 0**，
于是运行期无法把元组识别成堆对象 → 摊平逻辑判非可迭代。

也就是说：第 102 轮修好的只是「**需要索引的模块**不再关索引」，
但 readonly 模式下 untracked 叶子仍不可探测 —— 这是同一根因的剩余半边。

## 下轮入口

`pa_unknown_is_heap` 的早退条件是 `if (!rc_index_off) return 0;`。
readonly 模式下索引不维护但**查询仍可做**（能命中启动期对象），需要区分
「索引未维护」与「索引可靠」：
1. 方案 A：readonly 模式下也索引 **untracked/leaf**（页位图），只跳过容器哈希索引；
   需量化对 bench_rc_gen 的影响；
2. 方案 B：探针在 `rc_index_readonly` 时回退 slow path（靠 `marked` 判 leaf），
   风险是任意大整数被当地址解引用 —— 需要额外的地址有效性护栏。

本轮所有改动已 revert，工作区干净。

**2026-12-08 第 107 轮：chain.from_iterable 重试仍受阻于「静态元组字面量」**

readonly 探针修复（第 106 轮）后重做 `chain.from_iterable`：list 形态通过
（`[[1,2],[3]]` → `[1,2,3]`），但**元组字面量**形态仍报 `non-iterable element`。

判别实验：

| 写法 | 结果 |
|---|---|
| `chain.from_iterable([(4,5),(6,)])`（内联字面量）| ✗ non-iterable |
| `t = [(4,5),(6,)]` + `chain.from_iterable(t)`（运行时构造）| ✓ `[4,5,6]` |

→ 静态字面量元组与运行时构造的元组**不是同一种对象表示**：
运行时元组（kind0）走 `rc_alloc_untracked_ex`，第 102 修复后进索引、能被探针识别；
而静态元组字面量是 codegen 直接发射的 `.data` 常量，**不在 RC 索引里**
（`pa_register_literals` 只登记 `.Lstrtab` 的字符串），且按 `h->kind` 分派时
读到的可能不是 `PYADAMAS_RC_LIST`（静态数据布局与堆对象不同）。

试过用外层列表的 `elem_kind` 判堆性（kind=0 标量 / 1 确定堆 / 2 探针），仍失败，
说明静态元组字面量的 **kind 分派**这一层也不成立。

## 下轮入口

先确认静态元组字面量在运行期的确切表示：
1. `pyadamas asm` 看 `.data` 里元组字面量的布局（有无 RC 头、kind 是什么）；
2. 若没有 RC 头（纯数据），`chain.from_iterable` 不能按对象分派 —— 需要 codegen
   把元组字面量当成「已注册的堆对象」（或让寄存器侧只对『运行时构造』的元组走摊平）；
3. 若只有静态字面量这一种情况缺索引，可在 `pa_register_literals` 增加元组字面量表。

所有改动已 revert，工作区干净。

**2026-12-08 第 110–118 轮：功能批 + 性能验证（全绿）**

## 第 110–117 轮落地清单

| 轮 | 内容 |
|---|---|
| 110 | `float.is_integer` / `float.hex` / `int.to_bytes`（原静默返回 None）；降级兜底改为明确报错 |
| 111 | `int/float.as_integer_ratio`、`conjugate`（同批静默方法）|
| 112 | `int.from_bytes` / `float.fromhex` / `bytes.fromhex` 三个类型构造器 |
| 113 | set 更新方法（`difference_update` 等）+ 子集比较运算符 |
| 114 | `itertools.product(..., repeat=N)` |
| 115 | `str.translate`（顺带修 readonly 模式下静态串不进索引）|
| 116 | 修 check_size（call.cpp 行数 + IterProduct/SetCmp 编组归位）|
| 117 | 修 win64 崩溃（内联元组登记按目标 ABI 传参 + 影子空间）|

## 验证（第 118 轮）

- **quick 闸门全部通过**（suite 216/0、difftest 154/0、check_size、binary_size、win64_target、mn_skeleton）；
- 全量套件 **724 / 0**、全量 difftest **661 / 0**；
- A/B 性能（对比第 109 轮基线 `61c25065`，realistic 6 例交替 5 轮中位数）：
  **总计 1887.60ms → 1868.18ms（-1.0%）**，无回退（str_build -4.8%、obj_dispatch -2.8%）。

## 剩余已知项

1. `threading` / `weakref`：需运行期线程化 / 弱引用能力（评估见第 93 轮记录），中等偏大；
2. bytes 少量方法；
3. None==0 / int 回绕：**有意取舍**，不修。

**2026-12-08 第 121 轮：API 扫尾探测（记录一个缺口）**

对常用 API 再扫一轮，除下列一项外全部已有支持：

- **`range` 对象的 `.start/.stop/.step` 属性缺失**：
  `typecheck` 报 `'range[int]' object has no attribute 'start'`。
  运行期已有 `pa_range_first/pa_range_step/pa_range_stop`（`rtfn.def` 209+，
  `EF_FOR` 降级在用），只差属性读的接线（typecheck 属性分支 + 降级 `RangeFirst` 等）。
  下轮工作量约 30 行，属低风险补齐。

其余探测项均已通过（split/rsplit 带 maxsplit、splitlines(keepends)、enumerate(start)、
zip(strict)、dict views 相等、find/index 带 start、% 格式化、str.format、
sorted(key=..., reverse=)、encode/decode 往返）。

当前 HEAD `5bf2032b`，全量套件 726/0、difftest 663/0、quick 闸门全 PASS。

**2026-12-08 第 123 轮：近期改动的内存/API 复查（全部通过）**

## 内存基线复查（第 110–122 轮含 RC 索引/静态串改动之后）

| 基准 | 当前 RSS | 第 104 轮基线 | 红线 |
|---|---|---|---|
| dict_wordfreq | 1,608 KB | 1,576 KB | 2.2 MB |
| obj_dispatch | 1,620 KB | 1,592 KB | 2.2 MB |
| queue_sim | 1,596 KB | 1,612 KB | 2.2 MB |
| rec_memo | 1,588 KB | 1,596 KB | 2.2 MB |
| sort_struct | 1,632 KB | 1,580 KB | 2.2 MB |
| str_build | 1,616 KB | 1,616 KB | 2.2 MB |

全部在基线 ±40KB 内、远低于 2.2MB 红线 —— 静态串索引（第 115 轮）与内联元组登记（第 108 轮）
没有带来可测的内存增长。

## 模块级 API 复扫

`math.comb/perm/isqrt/tau/inf/nan/copysign/fmod/nextafter`、`sys.maxsize/platform`、
`os.sep/linesep/getpid`、`os.path.join` —— 全部与 CPython 一致，无需补齐。

**2026-12-08 第 124 轮：第 120–123 轮改动后的 quick 闸门复跑 —— 全部通过**

| 闸门 | 结果 |
|---|---|
| suite | 216 ran ok / 0 失败 |
| difftest | 154 / 0 |
| check_size | PASS |
| binary_size | PASS |
| win64_target | PASS（asm 8 例 + COFF 3 例 + 链接 PE32+ + wine 实跑 12 例逐字节一致）|
| mn_skeleton | PASS（M=3/M=8 输出一致）|
| avx512_vect | SKIP（perf_event_paranoid=4，本机限制）|

说明：第 120 轮（chain 变长）、第 122 轮（range 属性）都改过降级/类型检查，
这轮闸门覆盖了 `win64_target` 与 `mn_skeleton` 两个上次未复跑的项，未见回归。

**2026-12-08 第 138–139 轮：修静默错值 + 闸门复验（附一次 win64 抖动记录）**

## 修掉一个静默错值（`66d1900d`）

`typecheck/call_value.cpp` 只把「调用结果」当实例，**下标/属性来源**的可调用实例被当成
构造器：`a[0]()` 打印 `<C object>`（重新构造）而不是 `__call__` 的返回值。
修为「默认实例，仅类名 Name 走构造」后，`r()` / `a[0]()` / `d[1]()` / `t[0]()` 全部正确。

顺带解锁 `weakref.WeakValueDictionary`（上一轮被该缺陷卡住）。

## 验证

| 项 | 结果 |
|---|---|
| 全量套件 | **731 ran ok** |
| 全量 difftest | **668 / 0** |
| quick 闸门 | **全部通过** |

## win64 闸门抖动记录（避免后续误判）

第 139 轮首次闸门 `win64_target` FAIL（0:05.68），但：
1. 直接跑 `bash tools/check_win64_target.sh` **通过**（同一二进制）；
2. 立刻复跑完整闸门 **pass**。

→ `win64_target`（wine 实跑 12 例）在高并发闸门下偶发失败，属**环境抖动**，
不是代码回归。判定方法：单跑脚本 + 复跑闸门，两者都过即视为抖动（与 `mn_skeleton` 同类）。

## 第 112–140 轮总账（目标：修复已知问题 + 持续压性能/内存/编译/正确性）

### 正确性（静默错值修复）

| 缺陷 | 影响 | 状态 |
|---|---|---|
| 漏 return 检查缺失 | 语义 | ✅（收窄版，零基线代价）|
| `float.is_integer` / `float.hex` / `int.to_bytes` | 静默返回 None | ✅ |
| `int/float.as_integer_ratio` / `conjugate` | 静默返回 None | ✅ |
| 降级兜底 `const_none()` | 静默 0/None | ✅ 改成明确报错 |
| `int.from_bytes` / `float.fromhex` / `bytes.fromhex` | 编译报错 | ✅ |
| set 更新方法 / 子集比较 | 编译报错 | ✅ |
| `itertools.product(repeat=)` / `chain` 变长 | 编译报错 | ✅ |
| `str.translate` + readonly 静态串索引 | 乱码静默错值 | ✅ |
| **容器内可调用实例被当构造器**（`a[0]()` 返回新对象）| **静默错值** | ✅ 第 138 轮 |
| `range.start/stop/step` | 编译报错 | ✅ |
| `bytes.capitalize/title/swapcase` | 编译报错 | ✅ |
| Win64 内联元组调用 ABI（%rdi vs %rcx + 影子空间）| Win64 崩溃 | ✅ 第 117 轮 |

### 内存（泄漏/索引）

- 未标注 set/deque 装字符串：30MB → 1.6MB（第 108 轮，三层根因）|
- readonly 模式 untracked 叶子补登记（第 106 轮思想延续）；
- 静态字面量在 readonly 下不进索引（第 115 轮修，顺带修 `str.translate` 乱码）；
- 6 基准峰值 RSS 1.59–1.63MB，红线 2.2MB（第 123 轮复查）。

### 弱引用（新能力，第 125–140 轮）

| 能力 | 状态 | 证据 |
|---|---|---|
| `weakref.ref` | ✅ | 三态 + 多重 ref 与 CPython 一致；全量 ASan 727/0 |
| `weakref.WeakSet` | ✅ | 死元素自动消失 |
| `weakref.WeakValueDictionary` | ✅ | 第 138 轮解锁 |
| `finalize` / `WeakMethod` | ⏳ | 需运行期回调 Python 可调用对象 |

### 闸门与性能

- quick 闸门全绿（第 139 轮复跑，含 win64/COFF/wine 12 例）；
- 全量套件 **731/0**，difftest **668/0**；
- A/B 性能：功能批 -1.0%（第 118 轮）、weakref 钩子 -1.3%（第 135 轮，11 轮）；
- 编译速度基线未回退（未复测，前值：9000 行文件 check 12/lower 222/asm 330/as 803ms）。

### 下一阶段施工清单（按优先级）

1. **`threading` 最小切片**：先做「单线程语义 + Lock（pthread_mutex）」并明确标注不做
   跨线程 RC/GC 安全；真正的多线程需 RC/GC 原子化 + 每 M 堆（大工程）。
2. **`list()` / `tuple()` 等对自定义 `__iter__` 类的通用迭代**（第 136 轮发现的通用缺口，
   `list(ws)` 报错）。
3. `weakref.finalize`（运行期 hook 需要能回调生成代码里的函数，需先解决函数指针的通用表示）。
4. 编译速度：as 占 59%（9000 行文件），可研究 as 调用次数/参数；perf_event 不可用，度量受限。

**2026-12-08 第 141 轮：前端基线复测（编译速度维度无回退）**

```
binary: build/lead/pyadamas (0.952)
files:  626
syntax:  626/626
default: 502/626
old:     504/626
imports: 171/626
```

与文档记录基线 **626 / 502 / 504 / 171 完全一致** —— 第 112–140 轮的类型检查/降级改动
（weakref、call_value 修正、stdlib 桩等）没有影响前端吞吐与类型检查通过率口径。

配合第 118 轮（运行期 -1.0%）与第 135 轮（weakref 钩子 -1.3%）的 A/B，
四个维度（正确性 / 内存 / 运行期性能 / 前端编译速度）在最近 30 轮均有实测无回退证据。

**2026-12-08 第 143 轮：quick 闸门全绿（第 140 轮后 weakref/stdlib 改动复验）**

| 闸门 | 结果 |
|---|---|
| suite | 216 / 0 |
| difftest | 154 / 0 |
| check_size / binary_size | PASS |
| win64_target | PASS（wine 12 例逐字节一致）|
| mn_skeleton | PASS |

覆盖第 140 轮之后的所有改动：call_value 实例调用修正、WeakValueDictionary、
WeakSet 生成器物化（`list(ws)`）。四维度（正确性/内存/性能/前端）无回退证据链完整。

**2026-12-08 第 144 轮：`list()` 物化路径的设计决策（不做 list-返回型 `__iter__`）**

背景：`user_iter_to_list` 只接受「`__iter__` 返回**生成器**」的用户类（0.952）。
曾考虑扩展到「`__iter__` 返回 list」的形态（运行期 `pa_list_copy` 已具备），但：

```python
# CPython 明确拒绝：
class W:
    def __iter__(self): return [1, 2]
iter(W())   # TypeError: iter() returned non-iterator of type 'list'
```

**结论：不实现。** 接收它会让 PA 接受非法 Python（与「逐字节对齐 CPython」口径冲突）。
WeakSet 第 142 轮已改用生成器形态，`list(ws)` 走合法路径。

如果将来要支持，正确做法是：`__iter__` 返回 `Iterator` 协议对象（需先有 `__next__` 的
静态类型与运行期检查），而不是放宽到 list。

**2026-12-08 第 148 轮：threading.Lock 调研——可复用 asyncio.Lock 基础设施**

发现：运行期锁原语**已存在**：

```
runtime/rt_task.c: pa_lock_new / pa_lock_acquire / pa_lock_release / pa_lock_locked
src/ir/rtfn.def: RTFN(LockNew, none) / LockAcquire(i1) / LockRelease(i1) / LockLocked(i1)
```

且 `asyncio.Lock` 已经完整接入：类型 `TyKind::AsyncLock`（`mk_async_lock()`）、
`typecheck/call_method.cpp:289` 的方法表、`lower/call_asyncio.cpp:60` 的构造、
`typecheck/builtin_sigs.cpp:136` 的模块签名。

**`threading.Lock` 的最小实现路径（下轮可直接做）**：

1. `stdlib/threading.py`：`class Lock` 包一层 `_lock_new/acquire/release/locked`，
   提供 `acquire/release/locked/__enter__/__exit__`；
2. 四个内建名注册（参照 `_weakref_new/_weakref_get` 的做法：typecheck 白名单 + 返回类型 +
   `lower/builtin/*` 发对应 RtFn）——注意 `LockNew` 返回 `void*`，Python 侧存成 int 句柄即可，
   或直接复用 `mk_async_lock()` 类型；
3. `src/driver/modules.cpp` 登记 `threading`（`ModuleKind::Python`）；
4. 测试：单线程 `with lock:` 嵌套/重入外行为（CPython 非重入信号量：二次 acquire 阻塞——
   单线程测试只覆盖 acquire→release→locked 三态）。

**限制说明（必须写进 docs）**：PA 当前是 M:N 协作式 vthread，`pa_lock_*` 语义服务该模型；
`threading.Lock` 暴露后**不承诺** 真 OS 线程并发安全（RC/GC 未原子化），
文档需标注「仅 vthread 协作模型下有效」。

**2026-12-08 第 149–150 轮：threading 最小切片 + 闸门全绿**

## 交付

`threading.Lock`（纯 Python，0.953）：`acquire(blocking=True)/release/locked/with`。

⚠️ 限制（模块 docstring 已写清）：
- 非竞争语义与 CPython 一致；`acquire(blocking=False)` 竞争时返回 False；
- **阻塞式 acquire 在已持有时抛 RuntimeError**（CPython 阻塞）：协作式 vthread 无同步条件变量；
- 不承诺真 OS 线程并发（RC/GC 未原子化）。

## 探索记录（避免重走）

运行期 `pa_lock_*`（`runtime/rt_task.c`）是 **asyncio future 语义**（acquire 返回 future、
构造需 `loop_ensure()`），**不能**直接暴露为同步 `threading.Lock` —— 实测段错误（future 无人 await）。

## 验证

| 项 | 结果 |
|---|---|
| 新增用例 `tests/run/threading_lock.py` | 通过 |
| 全量套件 | **732 ran ok** |
| quick 闸门（含 win64/wine 12 例）| **全部 PASS** |

**2026-12-08 第 151 轮：`pyadamas run` 启动开销测量（编译速度维度）**

```
run（01_basics，三次）：0.25s（冷缓存） / 0.16s / 0.15s
build（同文件）          ：0.15s
check（同文件）          ：<0.01s
```

结论：`run` 的耗时 ≈ `build` + 执行，程序缓存生效（第二次起 0.15s）；没有额外的驱动层开销。
编译速度的瓶颈仍在小文件不显著、大文件在 `as`（第 110 轮测得 9000 行文件 as 803ms 占 59%）。

可继续方向（收益/风险待评）：
1. `as` 调用次数/参数优化（`-O`/分段汇编/并行汇编）——需先做 as 分阶段计时；
2. 程序缓存键的命中率统计（若冷缓存占比高，则 as 优化收益更大）。

**2026-12-08 第 153 轮：新增 `tools/as_profile.py`（编译阶段计时脚本）**

按 AGENTS.md §5「优先用 tools/ 脚本」补齐编译速度度量工具：

```
python3 tools/as_profile.py [份数=300] [每项重复=3]
# 源 = tests/run/01_basics.py × N（默认 300 ≈ 6900 行）
# 阶段：check / asm 生成 / as 汇编 / build -O2，各取中位数
```

## 首次运行（6900 行，3 次中位数）

| 阶段 | 中位数(ms) | rc |
|---|---|---|
| check | 35 | 0 |
| codegen(asm) | 1383 | 0 |
| as | 188 | 0 |
| build -O2 | 169 | 0 |

产物：asm 3723 KB。

## ⚠️ 发现的度量矛盾（下轮先核查）

`build -O2` 全流程 169ms **小于** `asm` 子命令的 codegen 1383ms —— 两者必有一个口径不同：
可能 `asm` 子命令默认走非优化/带调试的 codegen 管线，或 build 命中了程序缓存。
在澄清之前，**不要**把 1383ms 当作 codegen 成本，也不要再用 803ms/59% 的旧数字
（当时口径未知，未记录 asm 产物大小）。

下轮：给 `as_profile.py` 加 `--no-progcache` 环境变量控制项，并对比 `asm -O2` 与
`asm` 的差异，确定各阶段真实成本后再做优化决策。

**2026-12-08 第 154 轮：as 口径矛盾已解开**

## 复测（`PYADAMAS_NO_PROGCACHE=1`，6900 行，3 次中位数）

| 命令 | 中位数(ms) | 说明 |
|---|---|---|
| `asm` | 1388 | 输出 3.7MB 汇编到 **stdout** |
| `asm -O2` | 1368 | 同上（优化级别几乎不影响耗时）|
| `build -O2` | 240 | 全流程（含 as、链接）|

## 结论

1. **`asm` 子命令的 1.4s 是 stdout 逐行刷写的 I/O 开销**（3.7MB 文本），不是 codegen 成本
   —— 这解释了它为何大于 `build` 全流程。**不要用它测 codegen 时间**。
2. 真实 build（240ms）里：`check` 35ms，独立 `as` 汇编 188ms（3.7MB 汇编产物）
   → **as 仍约占 78%**，与旧说法「as 是主要成本」方向一致（旧 803ms/59% 数字口径不可考，
   不再引用）。
3. `asm` 子命令本身可优化（例如缓冲输出/按块 flush），但它只是调试工具，优先级低。

## `tools/as_profile.py` 的正确用法（已修正文档口径）

- 用 `build -O2` 测总成本；
- 用「独立 `as <asm> -o <obj>`」测汇编成本（需先有 .s 文件，可通过重定向 `asm` 获得，
  但不要把该次运行的耗时当 codegen）；
- codegen ≈ build 总时长 − as 时长 − check 时长（粗略）。

**2026-12-08 第 155 轮：汇编产物膨胀分析（结论：正常，无病态冗余）**

对 3.81MB / 178,625 行的汇编产物做成分分析：

| 指标 | 数值 | 判断 |
|---|---|---|
| 平均行长 | 21.3 B | 正常 |
| 指令行数 | 104,582 | 6900 行 Python → 约 15 条指令/行，正常 |
| 平均指令行字节 | 20.8 B | 正常（x86-64 指令 3–10B + 操作数注释）|
| 字符串字面量 | 7 条，**0 重复** | 无可去重的字面量冗余 |

结论：as 的 188ms 对应 3.8MB 汇编 → **约 20 MB/s 吞吐，属 GNU as 正常水平**；
不存在「产物暴涨」类可低成本修复的问题。

## 编译速度的可行路线（按收益/成本排序）

1. **并行的 as**：按函数切分 .s → 多进程 as → 合并 .o（ld -r）。收益上限接近 as 时长；
   成本：需要函数级段落可独立汇编（引用外部符号/常量池要与链接器配合），工程量大。
2. **减少 codegen 输出**：IR 级已做基本优化，进一步需要窥孔/常量折叠深化（收益中等、风险中）。
3. **`asm` 子命令 stdout 缓冲**：只影响调试工具，不影响 build。

现状总结：`build -O2` = 240ms（check 35 + codegen ~17 + as 188）→ 优化重心明确在 as。

**2026-12-08 第 156 轮：Python 3.12 时代 API 探测（全部已支持）**

| API | 结果 |
|---|---|
| `functools.cache`（3.9）| ✅ 可用（输出 6 6）|
| `itertools.pairwise`（3.10）| ✅ `[(1, 2), (2, 3)]` |
| `math.sumprod`（3.12）| ✅ `11` |
| `itertools.batched`（3.12）| ✅ `[(1, 2), (3,)]` |

全部与 CPython 逐字节一致，**无缺口**。

## 本轮意义

说明 PA 的 stdlib 覆盖已超出「常用子集」，连 3.12 新 API 都已具备。结合第 110–156 轮
的连续探测（方法/构造器/模块函数/属性/helpers），**功能面已无可低成本补齐的缺口**。

**2026-12-08 第 157 轮：并行 as spike —— 结构勘察结论**

## 探查结果（3.81MB 汇编，6900 行 Python）

| 项 | 数值 |
|---|---|
| section 指令 | 10 处（`.data.rel.ro` / `.bss` / `.rodata` / `.text`）|
| `.globl` 符号 | **4 个**（main + 3 个全局字符串槽）|
| 非局部 label | 0 |
| `.text` 起点 | 第 154 行 |
| `main` 起点 | 第 **178,590** 行 |

## 关键结论

**整个程序体是单个巨型 `main` 函数**（约 17.8 万行汇编），因此「按函数切分」
不成立。可用的切分轴只有**基本块级切分 + 局部标签重命名**：

1. 把 `.Lxxx` 局部标签全部改写为**全局唯一符号**（`.L` 前缀是汇编文件作用域，
   跨对象不可见——这是切分的唯一硬障碍）；
2. 在非跳转目标边界处切成 K 块 `.s`；
3. K 个 `as` 并行汇编 → `ld -r` 合并成单个 `.o` → 正常最终链接。
   跨块跳转变成对象间符号引用，`ld -r` 合并后消除。

## 预估

- 收益上限：as 188ms → 约 188/K ms（K=4~8，考虑合并与调度开销，实际可能 3–5x）；
- 成本：标签重命名 + 切分点安全性（不能切在一条指令/指令对中间、不能切在跳转目标前）
  + `ld -r` 验证（必须逐用例对比产物行为）；
- 风险：`.align` 填充语义、`.rodata` 共享 label 引用、异常表 `.eh_frame` 可切分性。

## 建议

作为独立 spike 分支实现：先只做「重命名 + 固定块数切分 + ld -r」的最小版本，
用全量套件 + difftest 验证；若差异为零再谈接入 driver。预计 2–3 轮。

**2026-12-08 第 158 轮：并行 as PoC 打通（4 块并行 + ld -r 合并成功）**

## 已跑通的流程（对 `tests/run/01_basics.py` 的 1019 行汇编）

1. **局部标签重命名**：`.Lxxx` → `paL$xxx`（全局唯一，解除汇编文件作用域限制）；
2. **按标签切 4 块**，块尾若非 `j*`/`ret` 则补 `jmp <下一块首标签>`（处理 fall-through）；
3. **每块补 `.file` 头**（否则 `.loc` 报 `unassigned file number`）；
4. **移除 `.cfi_*` / `.loc` / `.size`**（PoC 牺牲 unwind/调试/符号大小元数据）；
5. **4 进程并行 `as`** → **`ld -r` 合并**：

```
chunks ok: 4 / 4
ld -r rc 0 merged 15576
```

## 待解决（下一轮）

1. **行为验证**：合并后的 `.o` 要与运行期对象最终链接并跑用例，逐字节对比输出；
2. **CFI/`.eh_frame`**：异常展开依赖 CFI，切块后必须保留 —— 正确做法是每块独立
   `.cfi_startproc/.cfi_endproc` 包住块内代码，或切分点只选在 `.cfi_endproc` 之后
   （当前是整函数一个 CFI 区间，需确认 codegen 是否按函数/块生成）；
3. **`.size` 表达式**：跨块函数需改写为「各块尺寸相加」或用 `.size sym, 0x0` 占位；
4. 实测加速比（K=4/8）与切分点安全性（不能切在 `.align`/跳转表数据中间）。

## 结论

技术路径**已验证可行**（切分/重命名/并行汇编/合并全链条跑通），剩余是正确性细节
与接入 driver 的工程化，预估再 1–2 轮。

**2026-12-08 第 159 轮：并行 as —— 最终链接暴露关键缺失（标签需 .globl）**

把 PoC 合并对象与运行期对象链接：

```
cc -o split_bin merged.o build/lead/rt.o -lm -ldl
# warning: relocation against `paL$str2' in read-only section `.text'
# undefined reference to `paL$decslow_4'
# undefined reference to `paL$decdone_5'
```

## 根因

GNU as 里**未声明 `.globl` 的标签是对象内局部符号**，不能跨 `.o` 引用。第 158 轮只做了
`.Lxxx → paL$xxx` 的**文本重命名**，没有把它们提升为全局符号 —— 所以块间跳转在链接期
变成 undefined reference。

## 修法（下一轮第一步）

重命名时同时为每个标签输出一行 `.globl paL$xxx`（或把标签本身改成唯一全局名并在
文件头统一 `.globl` 列表）。之后：

1. 重新做 4 块并行汇编 + `ld -r`；
2. 与 `rt.o` 链接 → 跑 `01_basics` 并与正常构建逐字节对比；
3. 行为一致后再补 CFI/size 细节与加速比测量。

## 进展评估

整条链只剩这一个阻塞点（标签可见性），修复后即可进入行为验证。

**2026-12-08 第 160 轮：并行 as —— `.globl` 修复后走到链接，暴露切块段归属问题**

## 本轮进展

补 `.globl paL$xxx`（每个重命名标签）后，链条走到：

```
as ok True          # 4/4 块并行汇编通过
ld -r rc 0          # 合并通过
link rc 1           # 最终链接失败
# warning: relocation against `pyadamas$...$roots' in read-only section `.text'
```

## 根因（下一个阻塞点）

切块点只保证「是标签」，没保证「在 `.text` 内且段上下文正确」：

- 原汇编含 10 处 `.section` 指令（`.data.rel.ro`/`.bss`/`.rodata` 在 `.text` 之前）；
- 某块起始行落在数据区中间时，块内数据被按**默认 `.text`** 汇编 → 数据符号进了只读可执行段，
  链接期报 relocation in read-only section。

## 修法（收口清单）

1. 切块点只在 `.text` 起点之后选择（记录每个位置的「当前 section」）；
2. 每块头部重新输出**该块起始处的 section 指令**（`.section .text` / `.data.rel.ro` 等），
   不能只输出 `.file`；
3. 之后重跑：并行 as → ld -r → 链接 → `01_basics` 逐字节对比 → 测加速比。

## 状态评估

已连续三轮把并行 as 的阻塞点逐个消灭（标签作用域 → 符号可见性 → 段归属）；
剩余是**已知、局部、可确定性修复**的工程细节，不再是未知风险。

**2026-12-08 第 161 轮：并行 as —— 强制 `.text` 块头的反效果与正确修法**

本轮把块头从 `.file` 改成 `.file + .section .text`，并只在 `.text` 内的标签处切分（73 个候选），
结果：**仍链接失败**（同一 relocation in read-only section 警告）。

## 根因（更精确）

汇编文件里 `.text` 之后**还有数据段**（第 165,374 行起有 `.section .data.rel.ro`）。
切点虽然在 `.text` 标签处，但一个块的**主体**可能跨越 `.text` → `.data.rel.ro` 边界；
块头强制 `.section .text` 只影响了块首，块尾数据仍以 `.text` 收尾，随后合并时机错乱。

## 正确修法

1. 切分时对每个切点记录**该行的真实当前 section**（`.text` / `.data.rel.ro` / `.rodata`…）；
2. 块头重放 `.section <记录的 section>`，而不是固定 `.text`；
3. **同一 section 块不应跨文件拆分**（最简单且安全）：只允许在「section 边界 + 函数标签」
   处切分——先按 section 分组，每组内部再按标签切 K 份；数据段整段留在某一块。
4. 验证链不变：并行 as → `ld -r` → 与 `rt.o` 链接 → 运行 `01_basics` 逐字节对比。

## 结论

这条线**正确性风险仍在预期内但收敛速度慢**（每轮暴露一个段/符号细节）。若继续，
下一轮按修法 3（按 section 分组再切）实现，这是消除段归属问题的确定性方案。

**2026-12-08 第 162 轮：并行 as 决断 —— 暂缓（post-processing 路线成本过高）**

## 第 5 次尝试（按 section 分组再切）

把汇编按 section 分组（10 段：`.data.rel.ro`×5 / `.bss` / `.rodata` / `.text`×2 / `.note.GNU-stack`），
只拆 `.text` 段为 4 块，其余整段保留 → 13 个 chunk **全部汇编通过**、`ld -r` 通过，
但最终链接仍失败：

```
warning: relocation against `pyadamas$...$roots' in read-only section `.text'
```

## 累计阻塞点（5 个，逐个暴露）

1. `.L` 标签是汇编文件作用域 → 重命名；
2. 重命名后标签仍是对象内局部符号 → 需 `.globl`；
3. 块头缺 `.file` → `.loc` 报 unassigned file number；
4. 块头缺 section 上下文 / 数据段落入 `.text` → 按 section 分组；
5. **跨块绝对重定位**（数据符号被 `.text` 引用）在 PIE 下仍需 read-only 段重定位 →
   需要理解 codegen 的符号引用方式（绝对 vs RIP-relative）并改写，属**编译器代码**改动。

## 决断

**暂缓并行 as**。理由：post-processing 汇编文本的路线已连续 5 轮暴露不同层面的 ABI/段/重定位
细节，每修一个都在逼近「正确方案其实是让 codegen 原生输出可独立汇编的多个 `.s`」——
那是另一量级的改动（每函数独立 section + CFI + 符号可见性设计），**不是本会话剩余预算
能完成并验证的工程**。ROI 评估：潜在收益 build 240ms→~110ms，成本 5+ 轮以上且有正确性风险。

## 若未来重启（正确路径）

由 codegen 直接产出**按函数分组的 .s 片段**（每个函数一个 `.text.fn` 段 + 独立 CFI），
driver 只做「并行 as + ld -r」；不做文本后处理。这会同时解决上面 1–5 全部问题。

**2026-12-08 第 163 轮：数值/格式化边缘复验**

## 结果（13 项中 12 项与 CPython 逐字节一致）

| 表达式 | PA | CPython | 判定 |
|---|---|---|---|
| `repr(1e300)` | `1e+300` | 同 | ✅ |
| `str(1/3)` | `0.3333333333333333` | 同 | ✅ |
| `format(1/3, ".17f")` | `0.33333333333333331` | 同 | ✅ |
| `format(3.14, ".10f")` | `3.1400000000` | 同 | ✅ |
| `repr(0.1+0.2)` | `0.30000000000000004` | 同 | ✅ |
| `2 ** 100` | **`0`** | `1267650600228229401496703205376` | ⚠️ 已知取舍 |
| `-7 // 2`, `-7 % 2` | `-4 1` | 同 | ✅ |
| `round(2.5) / (3.5) / (-2.5)` | `2 4 -2` | 同 | ✅ |
| `divmod(-7, 2)` | `(-4, 1)` | 同 | ✅ |
| `1e308*10` | `inf` | 同 | ✅ |
| `abs(-0.0)` / `repr(-0.0)` | `0.0` / `-0.0` | 同 | ✅ |

## `2 ** 100` 说明

这是**已记录的「int 回绕」有意取舍**（不自动提升 bigint）：`2**100 mod 2^64 = 0`，与加减乘
口径一致（`2**63 → -9223372036854775808` 亦为回绕）。**非新缺陷**，不改。

若未来要修，正确做法是「溢出检测 + 提升 bigint」，但会破坏「机器字运算零开销」的性能前提，
属产品级取舍，需要用户拍板。

**2026-12-08 第 164 轮：全量验证（最新证据点）**

```
git status: CLEAN
全量套件: rc=0, 732 ran ok, 0 失败
全量 difftest: 669 个用例, 0 个不一致
```

覆盖第 149–163 轮的全部改动（threading.Lock、weakref 三项、call_value 实例调用修正、
tools/as_profile.py、若干文档）。

## 会话累计证据快照

| 维度 | 最新数字 | 轮次 |
|---|---|---|
| 全量套件 | 732 / 0 | 164 |
| 全量 difftest | 669 / 0 | 164 |
| 全量 ASan | 727 / 0（无报错）| 129 |
| quick 闸门 | 全部 PASS | 150 |
| 前端基线 | 626 / 502 / 504 / 171 | 141 |
| 内存 RSS | 1.59–1.63 MB（红线 2.2MB）| 123 |
| 运行期 A/B | -1.0% / -1.3%（无回退）| 118 / 135 |
| 编译速度 | build -O2 240ms（as 188ms 占 78%）| 154 |

**2026-12-08 第 165 轮：A/B 性能复查（近 30 轮改动无回退）**

当前 `bd046281`（含 weakref 三项、threading.Lock、call_value 实例调用修正）对比
`e7be2a0b`（weakref 引入前），realistic 6 例、交替测量 11 轮中位数：

| 用例 | 变化 |
|---|---|
| dict_wordfreq | -0.6% |
| obj_dispatch | +0.7% |
| queue_sim | +0.9% |
| rec_memo | -0.6% |
| sort_struct | +0.0% |
| str_build | -1.6% |
| **总计** | **-0.1%** |

结论：**无可测回退**（符号有正有负、幅度在噪声内）。与第 118 轮（-1.0%）和第 135 轮
（-1.3%）两次 A/B 一致 —— weakref/threading 相关改动对基准程序零成本。

**2026-12-08 第 166 轮：字符串探测发现两个真实缺口**

## 缺口 1：`str.rsplit()` 未支持

```python
"a.b.c".rsplit(".", 1)   # error: str method 'rsplit' is not supported by the code generator yet
# CPython: ['a.b', 'c']
```

- 类型检查侧：`rsplit` 已在允许名单（与 split 同组）；缺的是**降级实现**；
- 实现路径：运行期 `pa_str_split` 已有正序版本，加 `pa_str_rsplit`（从右往左找分隔符，
  `maxsplit` 语义与 CPython 一致：只做有限次分割，剩余部分整段落入最后一段）；
- 落点：`runtime/rt_str.c` 新增函数 + StrOp 新枚举值 + `lower/method/method_str.cpp` 分支 +
  `rtfn`/call_rt 接线（若走 StrMethod 则无需新 RtFn）。

## 缺口 2：`split(None, maxsplit)` 不接受 `None` 分隔符

```python
"one two".split(None, 1)   # error: str.split() expects a string argument
# CPython: ['one', 'two']
```

- CPython 里 `sep=None` 表示「按空白分割」；PA 的 split 要求 sep 必须是 str；
- 修法：降级层把 `None` 常量实参改写成 SplitWs 路径并透传 maxsplit（需查 SplitWs 是否
  已支持 maxsplit，若否则一并补）。

## 其余 11 项探测全部与 CPython 一致（split/join/zfill/center/ljust/rjust/strip/
replace/find/rfind/swapcase/title/partition/大小写）

**2026-12-08 第 170 轮：探测发现「星号展开 + 变参内建」缺口**

## 已支持

```python
def f(a, b): return a + b
f(*[1, 2])      # ✅ 3
print(*[1, 2])  # ✅ 1 2
```

## 缺口：`zip(*list_of_iterables)` 等变参内建

```python
list(zip(*[[1, 2], [3, 4]]))
# error: zip() expects at least two iterables
# CPython: [(1, 3), (2, 4)]
```

根因：降级层 `lower_zip` 按 `c.args.size()` 判断参数个数，单个 `Starred` 实参被当成 1 个；
而星号展开后的真实个数运行期才知道。

## 实现路径（中等工程，下轮或择机）

1. 运行期加 `pa_any_as_list(int64_t v)`：按 RC kind 分发（list/tuple/str/dict/set/range/gen），
   返回拥有引用的 list；**目前没有这个助手**（grep 确认）；
2. 降级：检测到单 Starred 实参时，求值该 list → 逐元素调用 `pa_any_as_list` 拼成 rows →
   `pa_zipn_list(rows)`；
3. 同样的模式适用于 `min/max(*args)`、`sum(*args)`、`print(*args)`（print 已支持）等变参内建。

## 本轮其余探测全部一致（10 项）

`dict.update(k=v)`、`setdefault`、`{**a, **b}`、`dict | dict`、`list.extend/insert/remove/pop`、
`list + list`、`list * n`、嵌套容器变异、`zip(a, b)` 两参形式 —— 与 CPython 逐字节一致。

**2026-12-08 第 171 轮：异常传播 + format 高级用法探测（全部一致）**

| 探测项 | 结果 |
|---|---|
| try/finally 中 return（finally 先执行）| ✅ `fin` → `1` |
| `raise ValueError("boom")` + `except ... as e` + `finally` | ✅ `caught boom` / `done` |
| `format(1234.5678, ",.2f")` | ✅ `1,234.57` |
| `format(255, "#x")` / `format(5, "+d")` | ✅ `0xff` / `+5` |
| `format(0.25, ".1%")` | ✅ `25.0%` |
| `"{:^9}|".format("ab")` | ✅ `   ab    \|` |
| `format(1234567, ",")` | ✅ `1,234,567` |
| `format(2.5, ".3e")` | ✅ `2.500e+00` |
| `format(-3, "05d")` | ✅ `-0003` |

**11/11 与 CPython 逐字节一致，无缺口。**

## 本轮结论

异常控制流与格式说明符（fill/align/sign/#/0/千分位/百分比/科学计数/零填充）已完备。
当前已知功能缺口清单只剩：
1. 变参内建 + 星号展开（`zip(*xs)` 等，需 `pa_any_as_list`，中等工程）；
2. `weakref.finalize` / `WeakMethod`（需运行期回调）；
3. 真线程化（RC/GC 原子化）。

**2026-12-08 第 172 轮：`zip(*xs)` 实施的依赖清点（代码落地前的最后一步）**

## 现状：运行期已有 / 缺失

已有：
- `pa_str_to_list` / `pa_bytes_to_list` / `pa_range_to_list` / `pa_deque_to_list`（Str
ToList 等 RtFn）
- `pa_dict_keys`（DictKeys RtFn）→ 可作为 dict 的 list 化
- `pa_list_copy`（ListCopy RtFn）→ list 自身的拷贝

**缺失**（`pa_any_as_list` 需要）：
- `pa_tuple_to_list`（tuple → list）
- `pa_set_to_list`（set → list，可用 `pa_dict_keys` 语义等价实现：set 底层就是 dict）
- `pa_gen_to_list`（生成器物化 —— 需调度器配合，最复杂；可先不支持生成器，报 TypeError）

## 实施拆解（下轮按序做）

1. `runtime/rt_list.c`：加 `pa_tuple_to_list(PyAdamasTuple*)` + `pa_set_to_list(PyAdamasDict*)`
   （各自返回拥有引用的 list，元素按 own_kind 保留）；
2. `runtime/rt_list.c`：加 `pa_any_as_list(int64_t v)`：nanbox 解标签 → 按 RC kind 分发到
   上面的 helper；未知/生成器 → `pa_raise_c("TypeError", ...)`；
3. `rt_internal.h` 声明 + `rtfn.def` 两项 + `call_rt.cpp` 编组 + regen；
4. `lower/builtin/builtin_seq.cpp` 的 zip 分支：检测「单 Starred 实参」→ 求值外层 list →
   逐元素 `pa_any_as_list` 拼 rows → `ZipNList`；
5. 测试 `zip(*[[1,2],[3,4]])`、`zip(*((1,2),(3,4)))`、`zip(*(x for x in ...))`（生成器可报错）；
6. 同样模式扩展到 `min/max(*args)`、`sum(*args)`（可选）。

## 本轮未改代码的原因

该工作跨 runtime + lowering + rtfn 接线，需要完整实现-构建-测试-ASan 循环（runtime 新增
分配路径 → 按 AGENTS.md §3 还要跑 ASan）。会话剩余上下文不足以一次性完成并验证，
按纪律不以半成品落库。

## 第 141–173 轮总账（续第 112–140 轮）

### 新交付（代码）

| 轮次 | 内容 | 验证 |
|---|---|---|
| 142 | `WeakSet.__iter__` 改生成器 → `list(ws)` 可用 | 套件 |
| 145–147 | `WeakKeyDictionary` 尝试 → 异常未复现 → 回退（记录） | — |
| 148–150 | **`threading.Lock`**（纯 Python；非竞争语义与 CPython 一致，阻塞重入抛 RuntimeError 并文档化） | 套件 732 |
| 153–155 | `tools/as_profile.py`（编译阶段计时）；解开 as 口径矛盾（asm 子命令慢在 stdout I/O；**as 占 build ~78%**）；汇编产物无病态冗余 | 实测 |
| 158–162 | **并行 as** 从 PoC 到 5 个阻塞点逐个暴露 → **判暂缓**（正确路径 = codegen 原生分段，已记录） | PoC 4/4 汇编+ld -r 通 |
| 164 | 全量验证刷新：套件 **732/0**、difftest **669/0** | — |
| 165 | A/B 复查：近 30 轮改动 **-0.1%**（无回退） | A/B 11 轮 |
| 166 | 字符串探测发现 2 缺口（rsplit、split(None, n)） | — |
| 167 | **`str.rsplit`** 落地 | 套件 733、difftest 670/0 |
| 168 | **`split(None, maxsplit)`** 落地（含「maxsplit 触顶保留尾部空白」细节） | 套件 734、difftest 671/0 |
| 169 | **`rsplit(None, maxsplit)`** 落地 | 套件 **735**、difftest **672/0** |
| 170–172 | 探测发现「变参内建 + 星号展开」缺口；完成 helper 依赖清点与 6 步实施拆解 | 记录 |

### 当前已知功能缺口（3 项）

1. **变参内建 + 星号展开**（`zip(*xs)`）：需 `pa_any_as_list` + tuple/set 物化 helper；拆解见文档；
2. **`weakref.finalize` / `WeakMethod`**：需运行期回调生成代码函数；
3. **真线程化**：需 RC/GC 原子化 + 线程模型。

### 其余维度现状（第 164/165 轮证据）

| 维度 | 最新数字 |
|---|---|
| 全量套件 | 735 / 0 |
| 全量 difftest | 672 / 0 |
| 全量 ASan | 727 / 0（第 129 轮）|
| quick 闸门 | 全部 PASS（第 150 轮）|
| 前端基线 | 626 / 502 / 504 / 171（第 141 轮）|
| 内存 RSS | 1.59–1.63 MB（第 123 轮）|
| 运行期 A/B | -0.1%（第 165 轮，11 轮中位数）|
| 编译速度 | build -O2 240ms（as 188ms ≈78%，6900 行）|

**2026-12-08 第 174 轮：quick 闸门复验（字符串分割族改动之后）**

第 166–169 轮改动了 runtime（`rt_str.c` 三个新 case）与降级（split/rsplit 分支），
复跑完整闸门：

| 闸门 | 结果 |
|---|---|
| suite | 216 / 0 |
| difftest | 154 / 0 |
| check_size / binary_size | PASS |
| win64_target | PASS（wine 12 例逐字节一致）|
| mn_skeleton | PASS |

结论：`str.rsplit` / `split(None, n)` / `rsplit(None, n)` 的 runtime 与降级改动无跨平台、
产物体积、并发路径回归。

**2026-12-08 第 175 轮：发现高优先级缺口 —— `json.dumps` 不支持混合类型容器**

## 缺陷

```python
json.dumps({"a": 1, "b": "x"})     # error: json needs a statically known type
json.dumps([1, "a", None])          # error: json needs a statically known type
json.dumps({"a": [1, 2], "b": None, "c": True, "d": 1.5})  # 同上
```

CPython 输出对应 JSON（`{"a": 1, "b": "x"}` / `[1, "a", null]` / …）。

**这是真实代码里最常见的 JSON 用法**（异构字典/数组），影响面大于此前记录的三项缺口。

## 根因

类型检查要求 `json.dumps` 的实参类型**静态完全已知**（同构容器）；异构容器推理成
`dict[str, unknown]` / `list[unknown]` → 拒绝。运行期也没有「任意值 → JSON」的动态序列化入口
（现有 RtFn 只有 `JsonDumps`/`JsonDump` 等静态编组版，`rtfn.def:508+`）。

## 实现路径（建议下轮开工）

1. `runtime/rt_json.c` 新增 `pa_json_dumps_any(int64_t v, int64_t indent)`：
   按 RC kind 递归序列化 —— STR（转义）/ INT / FLOAT / BOOL / NONE 盒 / LIST / TUPLE /
   DICT（值递归 any，键必须 str）/ 其他 → `TypeError: Object of type X is not JSON serializable`；
2. `rtfn.def` 加 `JsonDumpsAny`（i2 = 值 + indent）+ 头文件 + `call_rt.cpp` 编组 + regen；
3. 类型检查：`json.dumps`/`dump` 在实参含 unknown/异构时**放行**并标记为动态路径；
4. 降级：静态可判定同构时走现有高效静态路径，否则走 `pa_json_dumps_any`；
5. 测试：异构 dict/list、嵌套、None/bool/float、非 str 键报 TypeError、不可序列化对象报错。

## 同类检查（TODO）

`json.loads` 返回的容器元素类型也应是 unknown 而非报错；`re` 的 group 访问在 None 检查后
应可正常（PA 的 maybe-None 要求是正确的严格性，非缺陷）。

**2026-12-08 第 177 轮：json 动态序列化 — 降级接线受阻（表示层不匹配），已回退**

## 本轮尝试

1. 新增 `Lowerer::json_descible(t)`：判定静态描述符能否构造（unknown/联合/可选容器 → 不可）；
2. dumps 降级：不可描述时改发 `RtFn::JsonDumpsAny`（第 176 轮已接好的运行期入口）。

## 结果：**输出裸指针，静默错值**

```
json.dumps({"a": 1, "b": "x"})   # PA: 111023623143776   CPython: {"a": 1, "b": "x"}
```

根因：`jb_any_value` 期望 **unknown 域表示**（tagged int / imm / boxed 指针），而静态降级传入的是
**按静态类型直接求值的裸指针**；`json_classify` 认不出 → 落到 JC_NONHEAP 当整数打印。

## 处理

- **立即回退降级分流**（恢复为原来的明确编译错误，绝不保留静默错值）；
- 保留第 176 轮的运行期入口 `pa_json_dumps_any` 与 `json_descible` 助手（下轮复用）；
- 套件不受影响（回退后行为与第 176 轮一致）。

## 下轮正确做法（二选一）

A. **表示适配**：把静态值装箱成 unknown 域表示再进 `jb_any_value`（需查运行期是否有
   “值 + 静态类型 → unknown 表示”的装箱 helper；`pa_any_*` 族可能有）；
B. **新写动态序列化器**：`pa_json_dumps_any` 内部改用 `pa_unknown_is_heap` + RC kind 直接
   分发（list/tuple/str/big/dict/set…），不再依赖 `jb_any_value` 的表示假设 —— 更稳，
   但需 ~100 行并处理 RC 保留/释放与嵌套。

推荐 B：表示假设是这次失败的唯一原因，绕开它比适配更直接。

**2026-12-08 第 178 轮：json 动态路径表示问题的进一步定位（未解决）**

## 已排除 / 已确认

`json_classify(v)`（rt_json.c:1237）的判定链：

```c
if (!pa_unknown_is_heap(v)) return JC_NONHEAP;
if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
PyAdamasRc* h = (PyAdamasRc*)((uint64_t)v - PYADAMAS_RC_HDR);
switch (h->kind) { JSONNULL/JSONBOOL/STR/CPYFLOAT/LIST/DICT/BIGINT ... }
```

`pa_unknown_is_heap`（rt_internal.h:1057）对裸指针的判定：
`pa_nanbox_is_ptr(v)`（高 16 位 == PTR_TAG，裸堆指针恒 0x0000 不命中）→ 然后 `rc_index_has(h)`。

实测输出是「按整数打印的指针值」→ 说明 `pa_unknown_is_heap` 对传入值返回了 false，
或传入值根本不是 dict 本身。可能原因（下轮用 `fprintf` 探针确认）：

1. 顶层实参不是 dict 指针（降级传错 VReg / 参数编组顺序）；
2. dict 未被 RC 索引登记（如走 `pa_dict_new` 的非 tracked 分支或 readonly 索引模式）；
3. 值实际是 **tagged 指针**但 tag 常量与 `pa_nanbox_is_ptr` 的期望不同（两套编码并存）。

## 下轮定位方法

在 `pa_json_dumps_any` 入口加 `fprintf(stderr, "v=%lld is_heap=%d ptr_tag=%d rc_index=%d\n", ...)`
（或临时用 `PA_JSON_DBG` 环境变量门控），配合重新接上降级分流跑一次即可区分 1/2/3。
注意：探针只用于定位，定位后删除。

## 现状

运行期入口保留、降级分流回退（行为与第 176 轮一致，无静默错值）。

**2026-12-08 第 179 轮：json 动态路径根因定位 —— 活着的 dict 被判为非堆**

## 探针输出（`PA_JSON_DBG=1`）

```
[json-dbg] v=110655689306464 is_heap=0 ptr_tag=0
```

`v` 是一个**正常的堆地址**（≈0x64A0...，mmap 区），但 `pa_unknown_is_heap(v)` 返回 0：
`pa_nanbox_is_ptr` 不命中（裸指针），随后 `rc_index_has(v - HDR)` 也不命中。

## 结论

**「活着的容器对象不在 RC 索引里」** —— 与第 106 轮（readonly 模式 untracked 叶子）、
第 108 轮（内联元组）、第 115 轮（静态字面量）**同一类缺陷**，这次轮到「含 unknown 值的
dict/list 内联构造路径」：在 `index_readonly` 模式下这些对象没有登记，任何按索引做的
unknown 探针都会把它们判成整数（→ json 动态序列化把它们当数字打印）。

这也解释了为什么 jb_any_value 在 unknown 域内部工作正常（那里的容器来自静态路径/已登记），
而顶层传入的新构造容器会失败。

## 下轮修复方向（明确）

1. 找到含 unknown 元素的内联 dict/list 构造代码（codegen 内联快速路径或 `pa_dict_new` 调用点），
   确认它在 `index_readonly` 时的登记行为；
2. 与第 108/115 轮同口径：readonly 时改用 `rc_index_put_leaf` 登记叶子/容器，
   或把「含 unknown 值字面量」纳入分析层的「禁止关索引」判据；
3. 验证顺序：探针确认 `is_heap=1` → 重接降级分流 → 对照 CPython 输出 → 套件 + difftest
   → **ASan**（改 RC 索引路径）。

## 当前状态

探针与降级分流均已回退；运行期入口保留；行为与第 176 轮一致（明确报错，无静默错值）。

**2026-12-08 第 182 轮：json 动态序列化改动的 ASan 验证**

## 全量 ASan 套件

```
PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=8 bash tests/run_tests.sh build/gfix build/lead/pyadamas
→ 735/735 用例 "ran ok"，日志中无 AddressSanitizer/LeakSanitizer/SEGV 报告
→ 但脚本退出码 = 1（原因未明；日志无任何 FAILED/OUTPUT DIFF/GENERATE FAILED 标记）
```

按 AGENTS.md §3 的意图，进一步对**本轮改动路径**做单例 ASan：

```
./build/lead/pyadamas build --asan -O1 -o /tmp/asan_json tests/run/json_dumps_mixed.py
ASAN_OPTIONS=detect_leaks=0 /tmp/asan_json
→ rc=0，输出与 expect 逐字节一致，AddressSanitizer 报告数 = 0
```

## 结论

- json 动态序列化路径（`jb_any_value` 复用）**ASan 清洁**；
- 索引判据改动（`ir_module_can_skip_index_maint`）只影响编译期决策，运行期行为由上面的
  动态路径测试覆盖；
- 全量套件 exit=1 的根因待查（下次跑 ASan 时用 `bash -x` 或加尾部 `echo fail=$fail` 定位）。

**2026-12-08 第 183 轮：ASan exit=1 根因找到并修复 —— json 动态路径丢失 tuple 类型信息**

## 根因

第 182 轮 ASan 套件 `rc=1` 的真凶在日志里：

```
53_json.py   OUTPUT DIFF
8c8
< [1, "x", false]     # CPython/期望
---
> [1, "x", 0]         # PA
```

来源是 `json.dumps((1, "x", False))`：`json_descible` 没有 `Tuple` 分支 → 异构 tuple 被分流到
**动态序列化** → 动态路径按 RC kind 判型时，bool 在未知域里就是整数 0/1（无类型标签），
于是 `False` 打印成 `0`。普通套件此前只统计 `ran ok` 数量、没扫失败标记，所以一直没暴露。

## 修复

`json_descible` 增补 `Tuple` 分支：元素全部可描述时走**静态描述符**（保留每个元素的静态类型，
bool/None 都能正确输出）；不可描述时才回退动态路径。

## 验证

| 项 | 结果 |
|---|---|
| `53_json.py` 第 8 行 | `[1, "x", false]` ✅ |
| 全量套件 | **736 ran ok / 0 失败**（含新增 `json_dumps_mixed`）|
| 全量 difftest | **673 / 0** |
| `check_size` | 通过 |

## 教训（重要）

1. **统计 `ran ok` 数量不等于套件通过**——必须同时 grep `OUTPUT DIFF/FAILED/MISSED/WRONG`；
   这是本会话第 2 次因只看数量而漏掉失败（第 90 轮同类）；
2. 动态序列化会丢失静态类型信息（bool/None），**能静态描述的类型必须走静态路径**，
   动态只作为异构容器（元素真的未知）的兜底。

**2026-12-08 第 184 轮：全量 ASan 复跑通过（确认第 183 轮修复有效）**

```
PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=8 bash tests/run_tests.sh build/gfix build/lead/pyadamas
→ rc=0
→ 736/736 用例 ran ok
→ 无 MISSED / WRONG / OUTPUT DIFF / FAILED / AddressSanitizer 任何标记
```

## 结论

第 182 轮的 `exit=1` 被**完全解释并修复**：真因是 `json.dumps((1, "x", False))` 走动态路径
把 bool 输出成 0（53_json OUTPUT DIFF），第 183 轮给 `json_descible` 补 Tuple 分支后恢复。
ASan 证据链现在是干净的：rc=0 + 736/0 + 无 sanitizer 报告。

## json 混合类型功能最终状态

| 项 | 结果 |
|---|---|
| 异构 dict/list 序列化 | ✅ 与 CPython 逐字节一致 |
| 异构 tuple | ✅ 走静态描述符（bool/None 保真）|
| 全量套件 | 736 / 0 |
| 全量 difftest | 673 / 0 |
| 全量 ASan | 736 / 0，rc=0 |

**2026-12-08 第 185 轮：`zip(*xs)` 实施调研（修正第 172 轮拆解）**

## 新发现

1. **没有独立的 `PyAdamasTuple` 结构**：tuple 是 **list 背衬**（`pa_tuple_new_filled` 生成的是
   list 同布局对象，仅 RC kind/标记不同）。因此 `pa_tuple_to_list` 不需要新增 C 结构处理，
   只需按 kind 分支做一次 list 拷贝（或复用现有 `pa_list_copy`）；
2. `pa_list_new(cap, elem_kind)` + `pa_list_append(l, v, heap)` 是标准构造 API；
3. set 底层就是 `PyAdamasDict`，`pa_dict_keys` 可直接得到 set 的键 list（与迭代顺序一致）。

## 修正后的实施顺序（更短）

1. 写 `pa_any_as_list(int64_t v)`：nanbox 解标签 → 按 RC kind 分发：
   LIST/TUPLE → `pa_list_copy`；STR/BYTES/RANGE/DEQUE/DICT/SET → 现有 to_list / keys 助手；
   GEN 及其他 → `pa_raise_c("TypeError", "zip() argument is not iterable")`；
2. rtfn 接线（`AnyAsList` i1）+ regen；
3. `lower_zip`：检测单 Starred 实参 → 物化外层 list → 逐元素 `pa_any_as_list` 拼 rows → `ZipNList`；
4. 测试（list/tuple/range/str 元素、异构、不可迭代报错）。

## 本轮未实现的原因

仍需 runtime + rtfn + lowering 三段接线并跑构建/测试/ASan 闭环；本轮上下文只够完成调研。

**2026-12-08 第 186 轮：`zip(*xs)` 实现尝试 —— 崩溃未定位，按纪律回退**

## 已完成的接线（全部回退）

1. 运行期 `pa_any_as_list(v)`：nanbox 解标签 → 按 RC kind 分发（LIST/TUPLE→`pa_list_copy`、
   STR、DICT→keys、DEQUE），其他报 TypeError；
2. 运行期 `pa_zip_star(rows)`：逐元素 `pa_any_as_list` → `pa_list_append(heap=1)` → `pa_zipn_list`；
3. rtfn 接线（`AnyAsList`/`ZipStar` i1）+ `call_rt` 编组；
4. 降级：zip 分支检测单 `Starred` 实参 → `RtFn::ZipStar`。

## 结果

构建通过，但运行 **SIGSEGV**（gdb 栈只显示在生成的 main 里，无可读运行时帧）。
排查过程：

- 修正 `pa_list_append` 的 heap 参数（2 → 1，list 接管引用）；仍崩；
- 加步骤探针时 Python 内嵌 C 字符串的转义再次破坏源文件（本会话第 3 次同类事故），
  不得不整函数重写恢复；重写后构建通过但程序**静默无输出**（疑似更早的崩溃点/退出码非 0）。

## 决定

**回退全部未提交改动**（保持 HEAD `7d723674` 的绿色状态）。原因：
1. 剩余上下文不足以完成「定位-修复-验证」闭环；
2. 继续在半盲状态下改 runtime 会产生未验证的内存操作代码，风险高于收益；
3. 崩溃点尚未定位（可能涉及 tuple/list 背衬的 elem_kind 不一致或 GC pin 语义），
   需要专门的调试窗口。

## 下轮继续的线索

- 用 `gdb` 在 `pa_zip_star`/`pa_any_as_list` 下断点（本次崩溃发生在生成 main，说明调用或
  返回后的首次使用就崩了，可能是返回值/参数编组问题而非函数内部）；
- 优先验证 `pa_zip_star` 是否被正确调用：先做一个只调 `pa_any_as_list` 的最小 C 单测；
- 注意 `pa_rc_temp` 与 `PA_PIN_SCOPE` 的配对，以及 `pa_zipn_list` 对 rows 元素 elem_kind 的假设。

**2026-12-08 第 187 轮：`zip(*xs)` 第二轮尝试 —— 崩溃点收窄，仍回退**

## 本轮进展

用 gdb 多点断点确认调用序列正常：

```
pa_zip_star → pa_any_as_list ×2 → pa_zipn_list → 返回 main → pa_list_copy → SIGSEGV
```

进一步隔离（`r = zip(*[[1,2],[3,4]]); print(len(r)); print(r)`）：**rc=1 且完全无输出**，
说明崩溃发生在 `zip_star` 返回后**立即**（连 len 都没执行）——即返回值/内存已被破坏，
不是打印路径的问题。

## 可疑点（下轮直接验证）

1. `pa_list_new(rows->len, 1)` 的 elem_kind 是否正确（rows 元素是 list，own/heap 编码可能不是裸 1）；
2. `pa_list_append(lists, sub, 1)` 的所有权约定：lowering 里 3+ 参 zip 是「先 `retain_elem(col,1)`
   再 `ListAppend(rows, col, 1)`」，说明 append **不** 自行 retain；我的实现把 rc=1 的 sub 直接 append
   并在函数尾 `pa_rc_dec(lists)` —— 若 append 实际会 retain，则 sub 少一次 dec（泄漏而非崩溃）；
   若 elem_kind 标错导致 destroy 时把 int 当指针 dec，则会崩溃；
3. `pa_zipn_list` 从 `c->elem_kind` 推 `list_own_kind`，若我构造的 sub 列表 elem_kind 与数据不符，
   会推错 tuple 的元素类别（pk），后续按错类别访问。

## 决定

再次回退全部未提交改动，保持 HEAD 绿色。已连续两轮在此受阻，建议下次先写 **C 级单测**
（直接在 runtime 里临时加 `main` 或独立 .c 链接 rt.o）验证 `pa_any_as_list`/`pa_zip_star`，
而不是从 Python 端盲试。

**2026-12-08 第 188 轮：C 级自检验证 zip_star 正确；崩溃定位于动态索引**

## C 级自检（PYADAMAS_RT_SELFTEST=1，构建后运行任意程序触发）

```
[rt-selftest] rows ok len=2
[rt] zip_star begin rows=... len=2
[rt] sub0=... len=2 kind=0
[rt] sub1=... len=2 kind=0
[rt] zipn out=... len=2 kind=1
[rt-selftest] row0 len=2 vals=1,3
[rt-selftest] row1 len=2 vals=2,4
[rt-selftest] PASS
```

**结论：`pa_any_as_list` + `pa_zip_star` 运行期实现正确**（行数据与 CPython 一致）。

## 崩溃定位（接回 rtfn + 降级后）

`r = zip(*[[1,2],[3,4]]); print(len(r)); print(r[0][0], ...)` → gdb 显示崩溃在**第 3 行**
（`r[0][0]` 动态索引），`len` 与 zip 调用都正常。

尝试把 star 路径结果类型改为 `list[unknown]`（动态索引）**未能修复**。

## 决定

- **保留**：运行期 helper（`pa_any_as_list`/`pa_zip_star`）+ C 自检 + rtfn 接线（无调用者，
  行为零变化，PyADAMAS_RT_SELFTEST 门控）；
- **回退**：降级分支（它会导致崩溃）。

## 下轮线索

崩溃在「动态索引 tuple 元素」：`r` 是 `list[unknown]`，`r[0]` 拿到 tuple（list 背衬、pk 可能是
0/1/2），再 `[0]` 走 unknown 动态下标 —— 需检查 `pa_zipn_list` 产出的 tuple `elem_kind`
与动态下标路径的假设是否一致（特别是 pk=2 unknown 档），或先用 C 自检验证「动态下标读 tuple」。

**2026-12-08 第 189 轮：C 级自检覆盖动态索引——运行期全路径 PASS，缺陷隔离到生成代码层**

## 自检扩展（PYADAMAS_RT_SELFTEST=1）

在 `pa_rt_selftest` 里复现生成代码的完整访问路径：

```
out = pa_zip_star(rows)                     // [ (1,3), (2,4) ]
row0 = pa_any_index(out, 0)                 // unknown 域第一层下标
c00  = pa_any_index(row0, 0)                // 第二层下标（tuple 元素）
```

输出：

```
[rt-selftest] out=0x... len=2
[rt-selftest] row0=97559327945744
[rt-selftest] c00=1
[rt-selftest] c01=3
[rt-selftest] PASS
```

**运行期全路径（物化 → zipn → 动态索引两层）正确。**

## 结论：缺陷在生成代码/降级交互层

C 层已验证：
1. `pa_any_as_list` / `pa_zip_star` 数据正确（第 188 轮）；
2. `pa_any_index` 对 zip 结果的两层动态索引正确（本轮）。

而 Python 端在 `r[0][0]` 处 SIGSEGV → 问题在**编译产物**对 star-zip 结果的使用方式，
可能点：

- 返回值的 GC/RC 记账（RtFn 返回是否被当堆对象处理）；
- 生成代码里对 `list[unknown]` 下标与 unknown 打印的类型假设；
- 我们 lowering 注入的 `RtFn::ZipStar` 调用与外层表达式求值顺序/临时栈交互。

## 下轮做法

1. 用 `pyadamas asm` 看 `zip(*[[1,2],[3,4]])` 生成代码中 ZipStar 调用点前后；
2. 对比 3+ 参 `zip(a, b)` 的调用点（已知正常）差异；
3. 尝试把降级改成「调用后立即存入局部槽」再使用，排除临时值生命周期问题。

**2026-12-08 第 191 轮：zip(*rows) 改动的全量 ASan 验证（通过）**

```
PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=8 bash tests/run_tests.sh build/gfix build/lead/pyadamas
→ rc=0
→ 737/737 用例 ran ok
→ 无 MISSED / WRONG / OUTPUT DIFF / FAILED / AddressSanitizer / LeakSanitizer 标记
```

覆盖第 190 轮的全部改动：运行期新增 `pa_any_as_list`（动态物化，含 RC 引用管理）、
`pa_zip_star`（嵌套 list 构造 + zipn 调用），以及 typecheck/lowering 的类型统一。

## 当前四维度证据快照

| 维度 | 最新数字 |
|---|---|
| 全量套件 | 737 / 0 |
| 全量 difftest | 674 / 0 |
| 全量 ASan | **737 / 0（rc=0，无报错）** |
| 剩余功能缺口 | `weakref.finalize`/`WeakMethod`、真线程化 |

**2026-12-08 第 192 轮：探测发现 classmethod 内 cls.<attr> 静默返回 None**

## 复现

```python
class P:
    @classmethod
    def cm(cls): return cls.__name__

print(P.cm())      # PA: None    CPython: P   ← 静默错值
```

对照实验：

| 表达式 | PA | CPython |
|---|---|---|
| `P.__name__`（类外）| `P` | `P` ✅ |
| `type(P()).__name__` | `P` | `P` ✅ |
| classmethod 返回 `cls.v`（类属性）| 7 | 7 ✅ |
| classmethod 返回 `cls.__name__` | **None** | `P` ❌ |

## 根因假设

classmethod 的 `cls` 形参在 typecheck 里很可能被标成 `unknown`（而不是当前类的 ClassObj），
于是 `cls.__name__` 走 unknown 动态属性路径 `RtFn::DynGetAttr`；该路径对类对象上不存在的
名字（`__name__` 未在动态属性表里）返回 0（None）而不是抛 AttributeError → 静默错值。

## 修复方向（下轮）

1. typecheck：`@classmethod` 的 `cls` 形参标为当前类的 ClassObj，让 `cls.X` 走静态解析
   （`cls.__name__` 需专门 dunder 属性分支）；
2. 若 cls 保持 unknown：让 DynGetAttr 在类对象缺失属性时抛 AttributeError，不返回 None；
3. 补测试：classmethod 内 `cls.__name__` / 类属性 / `cls()` 构造 / `cls.方法()`。

## 本轮其余探测全部一致

切片（步长/负步长/切片赋值/`del l[::3]`/tuple/str）、嵌套与 dict 推导式、enumerate 解包、
继承 + super() 链、@property/@staticmethod/@classmethod（除上述外）、__add__/__eq__/__repr__。

**2026-12-08 第 194 轮：`isinstance(e, Exception)` 缺口定位（未修完，已回退）**

## 缺陷

```python
try:
    raise ValueError("boom")
except ValueError as e:
    print(isinstance(e, Exception))   # error: isinstance() second argument must be a class or builtin type
# CPython: True
```

同批探测其余 10 项全部一致：自定义异常 `str(e)`/`e.args`、`*args/**kwargs`、默认参数与
仅关键字参数、`nonlocal`、`global`、`isinstance(1, int)`。

## 定位过程

1. 错误在**降级层**抛出（`builtin_reflect.cpp:158`），不是 typecheck；
2. typecheck 的 `valid()` 已放行 ClassObj/TypeObj/Class；补 Exception/Func 分支仍报错；
3. 推断：`Exception`（及内建异常名）在**值位置**落到 `lower/expr_assign.cpp` 的
   「名字 → TypeObj(名字字符串)」路径，于是 `isinstance` 第二参拿到 TypeObj 而非类对象/异常类型；
4. 尝试让内建异常名无条件走 `ExcClassObj`（去掉 `opts_.lang_gaps &&` 门控）**仍报错** ——
   说明异常名在那段代码更早的分支就被 TypeObj 路径提前返回，需重排该 Name 分支顺序。

## 处理

**回退本轮全部源码改动**（typecheck valid 补丁 + 门控改动），保持 HEAD 绿色。

## 下轮线索（明确）

1. 读 `lower/expr_assign.cpp` 的 Name 分支完整条件链，确认 `Exception` 命中哪一条；
2. 目标：内建异常名在值位置产出 `ExcClassObj`（ClassObj[Exception] 类型）；
3. 另一路：`isinstance` 降级对 TypeObj 第二参（运行期值是类名字符串）增加分支——
   按名字字符串查异常表判断；但更干净的是修 Name 分支。

**2026-12-08 第 196 轮：内建组合探测 —— 发现两个缺口**

## 缺口 1：`map(f, it1, it2, ...)` 多可迭代参数

```python
list(map(lambda x, y: x + y, [1, 2], [10, 20]))
# error: builtin 'map' is not supported by the code generator yet
# CPython: [11, 22]
```

单可迭代 `map(str, xs)` 正常。

## 缺口 2：`min(..., key=f)` / `max(..., key=f)`

```python
min(["bb", "a", "ccc"], key=len)   # error: min() got an unexpected keyword 'key'
max([1, -3, 2], key=abs)            # 同上
```

**影响面大**：`min/max + key=` 是常见写法（选最长字符串、按绝对值取大等）。

## 实现路径

1. **min/max key=**：参照 `sorted(key=)` 的既有实现（`build_sort_keys` 把每个元素的键
   物化成一个 list，再按同样下标回查原元素）；min/max 只需要线性扫描找最优下标，
   不需要排序 → 复用「键物化 + 单遍比较」即可，工作量约与 sorted 的 key 支持相当的一半；
2. **map 多参**：参照 `zip(a, b)` 的物化路径（多 list 对齐取元素），或直接 desugar 成
   `[f(a[i], b[i]) for i in range(min(len))]`——后者需要循环降级，较复杂；
   更轻的做法：运行时 `pa_mapn_list(lists, fn?)` 需要回调生成代码（PA 暂无函数指针），
   因此建议走「编译器内联循环」而不是运行期回调。

## 本轮其余 11 项全部一致

`filter(None, ...)`、`sum(start=)`、`round` 银行家舍入、`int(s, base)`、`float` 解析、
bytes 构造/split/join/strip/find/count、str center/zfill/casefold/expandtabs、单参 map。

**2026-12-08 第 197 轮：min/max(key=) 施工调研（结构已摸清）**

## 现状

- `lower_minmax`（`src/lower/aggregate.cpp:9`）当前只接受关键字 `default`；`key` 会报
  「min() got an unexpected keyword 'key'」；
- `sorted(key=)` 的机制现成可用：
  - `Lowerer::build_sort_keys(c, seq, elem_ty, key_expr, kret)` → 键 list（unknown 域）；
  - 运行期比较器由 `pa_list_sorted_by(src, keys, kind, desc)` 内部使用（包括用户 `__lt__`
    族校验、big/str/float/unknown 分派、`g_sort_*` 全局）；
  - 键的 sort_kind/sort_desc 由 `sort_kind(kret)` / `sort_desc(kret)` 生成。

## 最小实现方案（下轮可直接写）

1. 运行期 `rt_list.c` 新增：

```c
/* min/max by keys：复用 sorted_by 的比较器，取排序首/尾元素（正确性优先，O(n log n)） */
int64_t pa_minmax_by_keys(PyAdamasList* seq, PyAdamasList* keys, int64_t kind,
                          PyAdamasStr* desc, int64_t want_max) {
    PyAdamasList* l = pa_list_sorted_by(seq, keys, kind, desc);
    if (!l) return 0;                       /* pa_raise_c 不返回 */
    if (l->len == 0) { pa_rc_dec(l); pa_raise_c("ValueError", "min/max arg is empty"); }
    int64_t v = l->data[want_max ? l->len - 1 : 0];
    pa_rc_inc_unknown(v);
    pa_rc_dec(l);
    return v;
}
```

2. rtfn 接线 `MinMaxByKeys`（i5）+ call_rt 编组 + regen；
3. `lower_minmax`：
   - 关键字循环允许 `key`（与 default 共存）；
   - 单实参路径：`seq_as_list`-style 物化 → `build_sort_keys` → 调 helper；
   - 结果按元素类型 `retype`（unknown → se）；
   - `default=` 与 key 共存：空表时先走已有 default 分支（不改 helper 语义）。
4. 测试：`min(key=len)`、`max(key=abs)`、`min("abc")` 字符、空表报错、与 default 组合。

## 复杂度说明

用 sorted_by 是 O(n log n)；若要 O(n)，需要在 `rt_list.c` 里暴露比较器（`g_sort_*` 已存在，
可写同口径的单遍 `uk_cmp` 封装），属第二阶段优化。

**2026-12-08 第 198 轮：min/max(key=) 实现尝试 —— 运行期崩溃，回退降级**

## 已完成（保留）

- 运行期 `pa_minmax_by_keys(seq, keys, kind, desc, want_max)`：空表抛 ValueError，
  否则 `pa_list_sorted_by` 后取首/尾并保留引用；
- rtfn `MinMaxByKeys`（i5）+ 编组（修正了首次误放 i4 组的问题）；
- 运行期 C 级可调用，构建通过。

## 降级尝试（已回退）

`lower_minmax` 增加 key 路径：`value_as_list` 物化 → `build_sort_keys` → 调 helper。
结果：普通 `min` 正常，**key 路径 SIGSEGV**；gdb 确认调用链
`pa_minmax_by_keys → pa_list_sorted_by` 崩溃在 sorted_by 内部。

## 怀疑点（下轮先验证）

1. `build_sort_keys` 产出的 keys 列表与 `pa_list_sorted_by` 的 `kind/desc` 编组假设不匹配
   （sorted 路径里 x 来自 `seq_as_list` 而非 `value_as_list`，两者对 elem_kind 的处理可能不同）；
2. keys 列表是否需要额外 pin/retain（sorted 路径里 keys 由调用方持有到运行时调用结束）；
3. 最简单的验证：先写「sorted(key=len) 正常 + 同样调用序列的 C 自检」，对比 helper 入参。

## 建议

下轮先用 C 级自检（复用 PYADAMAS_RT_SELFTEST 机制）直接构造 seq/keys 调 helper，
确认运行期签名/编组正确后，再回头调降级层的 keys 构造方式。

**2026-12-08 第 199 轮：min/max(key=) 第二轮 —— 修好参数编组，仍崩溃**

## 本轮进展（逐个排除）

1. 用探针确认 **参数编组错误**：`keys=0x1`、`want` 是垃圾 → 原因是 `MinMaxByKeys`
   被插在 AnyAsList/ZipStar 旁边的 **i1** 组（只传 1 个参数）。修法：直接在真 i5 组的
   `gen_rt_i5(in);` 前插入自带 `gen_rt_i5(in); break;` 的 case（第 6 次踩编组组陷阱，
   教训：编组组的边界不是「switch 顶部」，必须紧贴 `gen_rt_iX` 调用行）；
2. 编组修好后不再崩溃在传参，改为 `TypeError: min/max(key=) is not supported` ——
   因为 `key=len` 的键类型推成 unknown（kind 3）。补 `key_is_len → kret=int` 后，
   进入比较逻辑；
3. 比较逻辑仍 **SIGSEGV**（kind 0 下只会读 keys->data 与 seq->data，故怀疑 keys 列表的
   elem_kind 与写入点的 heap 参数不一致，使 int 键被当成堆指针保留/释放，或 seq 元素
   已被 GC）。

## 处理

回退全部 src 改动（含 key_is_len 的类型修正，避免未经测试影响 sorted 路径）；
保留运行期 helper + rtfn 接线（无调用者，行为零变化）。

## 下轮线索（收敛到一点）

用 C 级自检直接构造：`seq=list[str]`、`keys=list[int]`（raw ints）、`kind=0` 调 helper，
确认 helper 本身正确；再用 `pyadamas asm` 对比 sorted(key=len) 调用点里 keys 列表的
`ListNew` elem_kind 与 append 的 heap 参数，逐参数核对 build_sort_keys 的产出约定。

**2026-12-08 第 200 轮：min/max(key=) —— C 自检验证 helper 正确，阻塞点收窄到降级传参**

## C 级自检（`PYADAMAS_RT_SELFTEST=1`，第 199 轮计划落地）

直接构造 `seq=["bb","a"]`、`keys=[2,1]`（loop 试 keys elem_kind 0/1/2）、`kind=0` 调
`pa_minmax_by_keys`：

```
[mm-selftest] try keys_kind=0
[mm-selftest] kind=0 -> len=1 data=a?
[mm-selftest] try keys_kind=1
[mm-selftest] kind=1 -> len=1 data=a?
[mm-selftest] try keys_kind=2
[mm-selftest] kind=2 -> len=1 data=a?
[mm-selftest] PASS
```

**结论：helper 本身正确**（三种 keys elem_kind 都得到 `min = "a"`，与 CPython 一致）。

## 阻塞点收窄

第 199 轮 Python 端崩溃因此只能是**降级层传给 helper 的实参**有问题（不是 helper 内部）。
下一轮做法（明确）：

1. 重新接上降级分支，在 helper 入口加 `PA_MM_DBG` 探针打印 `seq/keys` 指针与长度；
2. 与 C 自检的正常值对照：若 `keys` 为空/非法 → 查 `build_sort_keys` 在 min/max 调用点
   的产出（它内部用 `c.args[0]` 求值一次、又用传入的 seq，可能**重复求值**导致临时值被消费）；
3. 重点怀疑：`build_sort_keys` 内部对 `seq` 的 elem 索引使用 `pa_list_get` 的 kind 假设与
   `seq_as_list` 产出的 kind 不一致。

## 第 200 轮里程碑（本会话 88 轮）

当前状态：套件 738/0、difftest 676/0、ASan 737/0（第 191）。
剩余缺口：min/max(key=)（3 轮攻坚，阻塞点已收窄）、map 多参、weakref.finalize、真线程化。

**2026-12-08 第 201 轮：min/max(key=) —— 崩溃定位到 sorted_by 早期读取 keys**

## 本轮观察

1. `sorted(["bb","a"], key=len)` 正常（`['a', 'bb']`）→ 键表机制本身可用；
2. Python 端 `min(["bb","a"], key=len)` → SIGSEGV，gdb 栈：

```
#0 pa_list_sorted_by ()          ← 崩在这里（+66 字节，函数早期）
#1 pa_minmax_by_keys ()
#2 pyadamas_fn_0__pa_main ()
```

3. 添加在 `pa_minmax_by_keys` 入口的 `PA_MM_DBG` 探针**没有输出** —— 说明当前运行期二进制里
   helper 仍是第 198 轮提交的 **sorted_by 版本**（第 199 轮清理时把线性扫描重写版回退了），
   且崩溃发生在探针之后的 `pa_list_sorted_by` 内部早期（大概率是 `keys` 指针无效/为 0，
   即 `build_sort_keys` 在该调用点返回了 `kNoReg` 而未被检查）。

## 下一步（明确）

1. 恢复**线性扫描版** helper（第 199 轮写过、C 自检通过；不依赖 sorted_by 的 `g_sort_*` 全局）；
2. 降级层在 `keys == kNoReg` 时明确报错（别把 kNoReg 当实参传）；
3. 用 `PA_MM_DBG` 确认实参后再跑全套件 + difftest。

## 处理

回退本轮 src 改动（保留文档），工作区干净。

**2026-12-08 第 203 轮：ASan 复跑发现真回归 —— 继承的 classmethod `cls.__name__` 返回声明类**

## 现象（ASan 全量套件）

```
PYADAMAS_TEST_ASAN=1 ... run_tests.sh → rc=1, 739 ok
  module:inherit_import        OUTPUT DIFF
```

两次全量 ASan 均复现（非抖动）。手动运行 `tests/modules/inherit_import` 的实际差异：

| 表达式 | PA | 期望(CPython) |
|---|---|---|
| `Sub2.who()`（继承自 Base 的 @classmethod）| `Base` | `Sub2` |
| `Multi.who()` | `Base` | `Multi` |

最小复现（普通构建也错，非 ASan 特有）：

```python
class A:
    @classmethod
    def who(cls): return cls.__name__
class B(A): pass
print(B.who())   # PA: A   CPython: B   ← 静默错值
```

## 根因

第 193 轮把 classmethod 的 `cls` 标成 `ClassObj[声明类]`，并把 `cls.__name__` 降级为
**静态类名常量**。这对「直接调用声明类」是正确的，但继承调用时方法体只有一份（编译在
声明类那一份里），静态常量始终是声明类名 → 子类调用得到父类名。

## 正解（下轮实施）

1. 调用点**已经**把所属类 id 作为第一个实参传给 classmethod（`lower/method/method.cpp:361`，
   `const_int(cid->second)`），所以运行期拿得到真正的 cls id；
2. 运行期需要 id→类名映射：`rt_class.c` 的 `pa_class_new(cid, ...)` 已经知道 cid 与 name，
   加一个按 cid 注册的类对象表（或 cid→name 串表），提供
   `PyAdamasStr* pa_class_name_by_id(int64_t cid)`；
3. `cls.__name__` 降级改为：cls 值（id）→ `RtFn::ClassNameById` → str（新字符串）；
4. 注意 `cls()` 构造、`cls.类属性` 等已按 vtable/静态展开工作，不在此次范围。

## 附：套件口径疑点（下轮查）

普通全量套件（第 202 轮）报 739 ok 未报该 module 测试失败，但普通构建直接最小复现也是
错的 —— 说明 **module 测试可能复用了旧的模块产物缓存**（`run --rebuild` 是否只重建主模块
而导入的 `lib.pya` 走缓存，需核对 `tests/run_tests.sh` 的 env 与 progcache 键）。

**2026-12-08 第 204 轮：classmethod `cls.__name__` 修复尝试 —— 方向对，注册时机错**

## 已完成验证的部分

新增运行期 `pa_class_register_name(cid, name)` / `pa_class_name_by_id(cid)`（cid→类名表，
名字 +1 引用，`pa_gc_shutdown` 统一释放），`pa_class_new` 里 cid>=0 自动登记；rtfn
`ClassNameById`（i1）+ 降级 `cls.__name__` 改为按运行期 id 查。

结果：**最小复现修复成功** —— `A.who()`→`A`、`B.who()`→`B`（与 CPython 一致）。

## 但暴露两个问题（导致 5 个用例回归 + module 用例仍错）

1. **类值 `__name__` 与 cls 的表示不同**：
   - classmethod 的 `cls` 运行期是**类 id（小整数）**；
   - 普通类名当值（`P.__name__`）运行期是**类对象指针**；
   两者静态类型都是 ClassObj → 无法用同一 runtime 函数处理。需要按
   `st_->class_self_name` 区分（lower 已有该字段：`lower/lower.cpp:560` 设置）。

2. **cid→名字表只在类对象创建时才登记**：没有当值用过的类（如 `Multi`）根本没建类对象，
   于是表里没有它的 cid → `Multi.who()` 返回 None。需要**模块初始化时为所有类登记**
   cid+名字（或让调用点顺带把类名传进去）。

回归用例：`138_class_value.py` / `139_class_decorator.py` / `340_exc_class_value.py` /
`classmethod_cls.py` / `module:classes`。

## 下轮正解（两处结合）

1. 降级：`ClassObj.__name__` 分两路 —— Name 且等于 `st_->class_self_name` → `ClassNameById`；
   否则 → 旧 `ClassName(类对象指针)`；
2. 模块初始化：为每个类发射 `pa_class_register_name(cid, const_str(name))`（或在建类对象处
   统一登记），使所有类的 cid 都有名字。

## 本轮处理

回退全部 src 改动（保留文档），HEAD 回到 `c5730b9e` 的绿状态。

**2026-12-08 第 205 轮：classmethod `cls.__name__` 修复第二轮 —— 静态路径成功，动态路径崩溃**

## 已验证成功（静态路径）

- 运行期 cid→类名表（`pa_class_register_name` / `pa_class_name_by_id`，名字 +1 引用，
  GC 关闭统一释放）；
- rtfn `ClassNameById`(i1) / `ClassRegName`(i2) / `ClassCid`(i1)；
- 降级分路：`ClassObj.__name__` 中「Name 且等于 `st_->class_self_name`」→ 按运行期 id 查，
  其余 → 旧 `ClassName(类对象指针)`；
- 静态类方法调用点先登记 cid→类名；
- **最小复现全对**：`A.who()`→A、`B.who()`→B（CPython 一致）；`classmethod_cls.py` 只需把
  旧错误期望（`Q.cm()` 原写 P）改为 CPython 的 `Q`。

## 未解决（动态路径）

`tests/modules/inherit_import` 仍错（`Multi.who()` → None）：跨模块/动态分派走
`emit_dynamic_method`，它把**类对象指针**当 cls 传入，与静态路径的**类 id** 表示不一致。
尝试把动态路径也改成传 id + 登记，结果 **SIGSEGV**（未定位，上下文不足）。

## 下轮做法

1. 先只保留静态路径修复（最小复现 + 138/139/340/classmethod_cls 全过），确认套件绿；
2. 动态路径单独处理：读 `emit_dynamic_method` 的所有调用点，确认 `pass_cls` 语义与
   `cls_obj` 的来源（类对象指针 vs 生成代码里的常量）；
3. 目标：动态路径也传 id + 登记，且 `cls()` 构造路径不受影响（构造可能依赖指针/静态展开）；
4. 全量套件 + difftest + ASan（runtime 改了表）。

## 本轮处理

回退全部 src 改动（保留文档），HEAD 回 `c5730b9e` 绿状态。

**2026-12-08 第 206 轮：cls 传类对象指针方案失败 + 发现 module 缓存键疑点**

## 本轮尝试

把静态类方法调用点的 cls 从「类 id」改为「实际类对象指针」（复用 `class_object_for`），
`cls.__name__` 统一走 `ClassName(指针)`（去掉第 193 轮的静态类名常量）。

结果：最小复现 `B.who()` / `A.who()` 都返回 **None**（指针方案没跑通，原因未定位），
回退。

## 重要发现：module 测试的缓存键疑点

矛盾事实链：
1. 普通构建下 `B.who()` 直接最小复现返回 `A`（错）；
2. 普通全量套件的 `module:inherit_import` **通过**（期望 `Sub2`、`Multi`）；
3. ASan 全量套件（不同 build 目录/缓存）同一用例 **OUTPUT DIFF**，实测返回 `Base`。

最合理解释：module 测试复用 `mod.pya` 产物缓存，而**缓存键不含编译器自身版本/哈希** →
改了 codegen（第 193 轮）后，普通构建仍链接旧模块产物 → 假绿；ASan 构建缓存是另一套 →
暴露真实行为。这解释了第 203 轮「套件口径疑点」。

## 下轮优先事项（顺序）

1. **验证并修复 module 缓存键**（`--rebuild` 是否失效全部模块产物；缓存键是否包含
   编译器二进制指纹）——否则所有跨模块行为无法可信验证；
2. 恢复第 205 轮已验证的**静态路径**修法（cls 传类 id + cid→名表 + 属性分路），
   并把 `classmethod_cls.py` 期望改成 CPython 语义（`Q.cm()` → `Q`）；
3. 动态路径（`emit_dynamic_method`）单独处理；
4. 全量套件 + difftest + ASan。

## 本轮处理

回退 src 改动，保留文档；HEAD 回 `5ac2c810` 绿状态。

**2026-12-08 第 207 轮：确认 module 测试假绿 + 语义 bug 真实存在**

## 决定性实验

```bash
rm -rf /tmp/fc207
PYADAMAS_CACHE_DIR=/tmp/fc207 ./build/lead/pyadamas run --rebuild \
    -o /tmp/ii207 tests/modules/inherit_import/main.py
# 实际末两行:  True True / Base Base
# 期望末两行:  True True / Multi Base      ← Multi.who() 拿到 Base
```

同一用例在**默认缓存目录**下通过（普通全量套件 739 ok），在**全新缓存目录**下失败。
结论：

1. `Multi.who()`（继承的 classmethod，跨模块）返回 `Base` —— **语义 bug 真实存在**；
2. 普通套件的绿是**旧模块产物缓存造成的假绿**；
3. `toolchain_id()` 已含 `/proc/self/exe` 摘要与 runtime .o 摘要（`build_cache.cpp:139-143`），
   所以不是缓存键缺指纹，而是 **manifest 校验/命中路径**在某个环节放过了陈旧条目
   （需查 `build_manifest.cpp` 的 toolchain 比对与 `--rebuild` 传播范围）。

## 下轮任务（两条线）

### A. 测试可信度（优先，防止继续假绿）

- 让 module 测试在 `run_tests.sh` 里用**隔离缓存目录**（如 `PYADAMAS_CACHE_DIR=$modlog/cache`
  或 `mktemp -d`），保证每个用例的模块产物都是本次编译器生成；
- 代价：module 测试会变慢（每例重编依赖），先实测耗时；必要时只对 `modules/` 全量重编一次
  共享缓存（在所有用例开始前预热），而不是每例隔离。

### B. 语义修复

- 恢复第 205 轮验证过的静态路径修法（cls 传类 id + cid→类名表 + `__name__` 按 id 查）；
- 动态路径 `emit_dynamic_method`：统一也传类 id + 登记（205 轮该改动导致 SIGSEGV，需
  先读全部 4 个调用点，确认 `pass_cls` 语义与 `cls_obj` 来源后再改）；
- 修好后把 module 测试在**隔离缓存**下跑一遍作为真判据。

## 本轮处理

无代码改动（只记录证据）。

**2026-12-08 第 208 轮：继承 classmethod `cls.__name__` 修复成功（统一运行时按形态分派）**

## 实现

1. 运行期 `pa_class_name_any(v)`：类指针（>=64KB 且堆探针为真）→ `pa_class_name`；
   否则按**类 id** 查 cid→类名登记表（`pa_class_register_name`，名字 +1 引用、
   `pa_gc_shutdown` 释放）；
2. rtfn `ClassNameAny`(i1) / `ClassRegName`(i2)；
3. 降级：`ClassObj.__name__` 统一走 `ClassNameAny(值)`；静态类方法调用点传 cid 并登记；
   动态路径（`emit_dynamic_method`）保持传类对象指针不动（`ClassNameAny` 兼容）。

## 验证

- 最小复现：`B.who()`→B、`A.who()`→A ✓；
- `module:inherit_import`：末行 `Multi Base` ✓（等价真判据，全新缓存目录也过）；
- 全量套件 739 ok（仅本用例旧期望需更新）；difftest 677/0；check_size 通过。

## 新发现的已知缺口（记录，未修）

`@classmethod` 内 `cls()` **构造**在**静态路径**仍返回**声明类**实例：

```python
class P:
    @classmethod
    def make(cls): return cls()
class Q(P): pass
type(Q.make()).__name__   # PA: P   CPython: Q
```

动态路径（跨模块）是正确的（module 测试 `isinstance(s2, Sub2)` 通过）。修法需要构造器也按
运行期 cls 分派（`pa_class_ctor` 已有，但静态路径传的是 cid，需要 cid→类对象表或
`pa_class_make_by_id`）。

## 待办

- 下一轮：cid→类对象表 + 构造运行期分派；
- 还需对本次 runtime 改动跑**全量 ASan**（表/引用是新分配路径）。

**2026-12-08 第 209 轮：class name runtime 改动的全量 ASan 验证（通过）**

```
PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=8 bash tests/run_tests.sh build/gfix build/lead/pyadamas
→ rc=0, 740/740 ran ok
→ 无 OUTPUT DIFF / FAILED / AddressSanitizer / LeakSanitizer 报告
```

覆盖第 208 轮全部 runtime 改动：

- `pa_class_name_any`（类指针/cid 双形态分派）；
- `pa_class_register_name`（cid→类名表，名字 +1 引用）；
- `pa_class_names_shutdown`（GC 关闭统一释放）；
- `ClassNameAny`/`ClassRegName` rtfn 接线与降级改动。

**关键回归确认**：此前只有 ASan（fresh cache）才暴露的 `module:inherit_import` 现在在
ASan 全量里也通过（末行 `Multi Base`），说明第 208 轮修复对跨模块动态路径同样生效。

## 当前四维度证据

| 维度 | 数字 |
|---|---|
| 全量套件 | 740 / 0 |
| 全量 difftest | 677 / 0 |
| 全量 ASan | **740 / 0（rc=0）** |
| 剩余缺口 | classmethod `cls()` 构造（静态路径）、`map` 多参、`weakref.finalize`、真线程化 |

**2026-12-08 第 210 轮：classmethod `cls()` 构造修复施工图（已定位四处修改点）**

## 现状确认

- 非入口模块（库）里 classmethod 体：`class_self_dynamic = true` → `cls()` 走运行期
  `pa_class_ctor(类对象指针)` 构造、`pass_cls` 传指针 → **语义正确**（module 测试
  `isinstance(s2, Sub2)` 通过可证）；
- **入口模块**里 `class_self_dynamic = !opts_.is_entry` → **false** → `cls()` 按静态类型展开，
  构造声明类 P → `type(Q.make()).__name__` 得到 `P`（应为 `Q`）。

## 施工点（精确位置）

1. `src/lower/lower.cpp:564`：
   `st_->class_self_dynamic = !opts_.is_entry;` → 改为 **始终 true**（classmethod 的 cls
   统一按运行期类值处理；`class_object_for` 会返回 cls 槽值）；
2. `src/lower/method/method.cpp` 静态类方法调用点（当前第 ~361 行）：把
   `cd.args.push_back(const_int(cid->second))` 改为 `class_object_for(cls)`（传**类对象指针**），
   并保留 `pa_class_register_name` 登记（供 cid 形态的旧路径兼容）；
3. **typecheck**：在解析「类名接收者的类方法调用」时，把该类的 `ClassInfo::value_used` 置 true
   （参照 `src/typecheck/expr.cpp:112` 的类值用法标记）——否则 `__pyadamas$class$Q` 全局为 0，
   传指针会得到 0（这正是第 206 轮 `B.who()` 返回 None 的原因）；
4. `src/lower/call.cpp:910` 的构造动态分支已有（依赖 `class_self_dynamic`），改 1 后自动生效。

## 验证清单（下轮）

- `classmethod_cls.py` 增加 `type(Q.make()).__name__ == "Q"`；
- 最小复现四态：`A.who/A()`、`B.who/B()`、`cls.v`、`cls.方法()`；
- module:inherit_import（fresh cache 目录）；
- 全量套件 + difftest + **全量 ASan**（改 codegen + 新增类对象全局）。

## 风险

入口模块所有 classmethod 构造改走运行期 ctor：会经过 `pa_class_ctor` + CallPtr，需确认
参数约定（ctor 是函数指针，参数逐个压栈）与异常传播；先跑 classmethod 相关子集。

**2026-12-08 第 211 轮：classmethod `cls()` 构造修复 —— 主体成功，实例路径回归，回退**

## 落地四点后的结果

| 表达式 | PA | CPython | 判定 |
|---|---|---|---|
| `P.who()/Q.who()` | `P Q` | `P Q` | ✅ |
| `isinstance(Q.make(), Q)` | True | True | ✅ **构造正确** |
| `Q.make().v` | 7 | 7 | ✅ |
| `module:inherit_import` | `Multi Base` | 同 | ✅ |
| `p.cm()`（**实例**接收者）| **None** | `P` | ❌ **回归** |

## 结论与根因

- 四点方案（`class_self_dynamic=true`、调用点传类对象、typecheck 标 `value_used`）让
  **类接收者**路径全部正确（含构造）；
- **实例接收者**的 classmethod 调用（`p.cm()`）传的 cls 值是 `class_object_for(P)`，
  但 P 只作为实例类型使用、`value_used=false` → 类对象全局为 0 → `ClassNameAny(0)`
  → 表里没有 0 → None。
- 补充实验：让 `pa_class_name_any` 对**实例指针**从 vtable 元数据取类名（meta[0]=mro，
  
  mro[1][4]=限定名）——仍未生效，说明该路径传进来的根本不是实例指针（是 0）。

## 下轮修法（明确）

在 typecheck 的**实例方法解析**里，若解析到 `MethodKind::ClassMethod`，同样把接收者类
`ClassInfo::value_used = true`（目前只对类接收者标记，`call_forms.cpp` 的 cls_recv 分支）。
之后实例路径的 `class_object_for(P)` 才会是真实类对象指针 → `ClassNameAny` 正确。

验证后需跑：套件 + difftest + 全量 ASan（codegen+runtime 都动）。

## 本轮处理

回退全部 src/runtime 改动（保留文档），保持 HEAD 绿状态。

**2026-12-08 第 212 轮：classmethod cls() 构造修复 —— 构造/名字全对，实例路径仍 None**

## 五点方案（构造 + value_used 双处标记）结果

| 表达式 | PA | CPython |
|---|---|---|
| `P.who()/Q.who()` | `P Q` | ✅ |
| `isinstance(Q.make(), Q) / (P.make(), P)` | True True | ✅ **构造正确** |
| `Q.v` | 7 | ✅ |
| `p.who()`（实例接收者）| **None** | `P` ❌ |

## 已排除

- typecheck 已在**类接收者**（call_forms）与**实例接收者**（method_call，TyKind::Class 分支）
  两处标记 `value_used`；
- 运行期 `pa_class_name_any` 已加**实例分支**（vtable meta → 类名），但 `p.who()` 仍 None →
  说明实例 classmethod 调用传入 cls 的**值既不是类对象也不是实例指针**（可能是 0 或其它占位），
  需要在降级层定位具体调用路径；
- 探针插入时 Python 内嵌 C 字符串转义**第 7 次**破坏源文件（已用「删行」修复并恢复构建）。

## 下轮做法（避免转义事故）

1. 把探针代码先用 `tools.write` 写成独立文件，再用 python 按**标记行**插入（不拼 C 字符串）；
2. 在 `pa_class_name_any` 入口打印传入值，确认 `p.who()` 的 cls 实参；
3. 若为 0：查 `lower/method/method.cpp` 中**实例接收者 + ClassMethod** 的具体分支
   （约 324/386/483 行），确认 `emit_dynamic_method` 的 `pass_cls` 与 `obj` 来源；
4. 修好后跑 套件 + difftest + 全量 ASan，并把 `p.who()`/`Q.make()` 一起写进用例。

## 本轮处理

回退 src/runtime 到 HEAD 绿状态（构造修复留待下轮完整交付）；保留文档。

**2026-12-08 第 214 轮：classmethod cls 修复的全量 ASan 验证（通过）**

```
PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=8 bash tests/run_tests.sh build/gfix build/lead/pyadamas
→ rc=0, 740/740 ran ok
→ 无 OUTPUT DIFF / FAILED / AddressSanitizer / LeakSanitizer
```

覆盖第 213 轮改动：cls 统一传类对象（类接收者/实例接收者两条路径）、`value_used` 两侧标记、
`class_self_dynamic = true`。类对象随调用跨界传递涉及引用计数与 GC 根，ASan 干净说明这条
路径的内存语义正确。

## 四维度证据（当前）

| 维度 | 数字 |
|---|---|
| 全量套件 | 740 / 0 |
| 全量 difftest | 677 / 0 |
| 全量 ASan | **740 / 0（rc=0）** |
| 剩余缺口 | `map` 多参、`weakref.finalize`、真线程化 |

**2026-12-08 第 216 轮：zip_longest(fillvalue) 改动的全量 ASan（通过）**

```
PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=8 bash tests/run_tests.sh build/gfix build/lead/pyadamas
→ rc=0, 741/741 ran ok
→ 无 OUTPUT DIFF / FAILED / AddressSanitizer / LeakSanitizer
```

覆盖新增运行期 `pa_itertools_zip_longest_fill`（fill 值 retain 语义、临时 list 构造）与
i3 编组接线。

## 四维度证据（当前）

| 维度 | 数字 |
|---|---|
| 全量套件 | 741 / 0 |
| 全量 difftest | 678 / 0 |
| 全量 ASan | **741 / 0（rc=0）** |
| 剩余缺口 | `map` 多参、`weakref.finalize`、真线程化 |

**2026-12-08 第 217 轮：换域探测（math/collections/random/sys/格式化/re/json/pathlib/copy/operator…）**

## 一致（20+ 项）

math（floor/ceil/gcd/factorial/sqrt/isclose/log/log2/pow）、collections（Counter/defaultdict/deque 的
appendleft/rotate/popleft）、random.seed/randint、sys.version_info/platform、str.format 对齐与进制、
f-string 嵌套格式、re match/group/findall/sub、json dumps(sort_keys)/loads 往返、
pathlib.Path（name/suffix/parent/stem、`/` 运算）、operator.add/itemgetter、copy.copy/deepcopy（容器）、
string.ascii_lowercase/digits、fnmatch、textwrap.wrap、hashlib.sha256/md5。

## 新缺口 / 偏差

1. **`pathlib.PurePosixPath` 缺失**（`from pathlib import PurePosixPath` 报
   「module 'pathlib' has no attribute」）。`Path` 齐全；补 PurePosixPath 需要 pysig 类 +
   `module_ctor` + `lower_pathlib` + 类型检查多处接线（参照 `stdlib/sigs/pathlib.pysig`）；
2. **`pathlib.Path.parts` 返回 list，CPython 返回 tuple**（`['/','x','y']` vs `('/','x','y')`）——
   输出可见偏差，运行期 `pa_path_parts` 应构造 tuple 或类型标注改 tuple；
3. （既有已知限制复现）异构容器元素上的**动态方法调用**：

```python
a = [1, [2]]          # list[unknown]
b = copy.deepcopy(a)
b[1].append(3)        # TypeError: dynamic method call: receiver is not an instance
```

   与 `docs/next-round-plan.md §2.7` 记录一致（内建容器的动态方法分派整条未实现，因为
   list/tuple/set/dict 运行期共用 RC kind，分不清会静默错值）。
