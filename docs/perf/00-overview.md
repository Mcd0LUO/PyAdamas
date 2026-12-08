# 00 — 运行时性能总纲：消 RC / 消 GC / 消对象 / 确定性

> 2026-12-08，lead + 三个并行子代理（mem / repr / det）的三路研讨汇总。
> 输入：[01-ownership-rc-gc.md](01-ownership-rc-gc.md)（472 行 / 12 项深挖）、
> [02-representation-objects.md](02-representation-objects.md)（499 行 / 11 项深挖）、
> [03-determinism-backend.md](03-determinism-backend.md)（456 行 / 12 项深挖）。三份报告合计约 100 条技术条目。
> 本文只做三件事：**给判断、给顺序、给门槛**；细节、算法、行号与出处都在子报告里。
> 数字口径：引用既有实测的标 [实测]（出处见子报告），外推一律标「估算」；本文没有新跑任何基准。
> 基线 HEAD `78c22ef3`（0.952）。

---

## 0. 六个判断

| # | 判断 | 依据 | 置信度 |
|---|---|---|---|
| 1 | **「RC 是全局大头」不成立；「RC 在对象/容器密集代码里是一阶成本」成立。** | borrow 命中时 obj_dispatch 指令 −43.2%/墙钟 −32.7% [实测]；但 18 基准只命中 3 个、daily 44 案聚合 −0.1% [实测]，多数基准 flag-on/off 产物逐字节相同 | 高 |
| 2 | **已判负的是「局部模式匹配式 RC 消除」这条路径，不是「消 RC」本身。** | 0.844 放宽根来源：合成用例 −48.8%、daily ±0% 后回退 [实测]；剩余未吃的是**每分配固定成本**（rc_link/unlink、索引、young 记账），它不依赖形态密度 | 高 |
| 3 | **「消对象」在 12 基准上没有靶子；最大头寸是中间字符串、寻址与边界检查，不是逃逸分析。** | 10/12 基准源码容器字面量 ≤3、只有 binary_trees 有类（已 0.66× C++）、0 个 `.items()`；全仓 `grep -i escape src/` 零个逃逸分析 [实测/统计] | 高 |
| 4 | **确定性已经比预期干净：把它写成契约，比继续优化更值钱，而且是让 GC 变懒的前提。** | dict/set 插入序、无哈希种子、无 FMA、GC 不跑 `__del__` 且对输出不可见、TimSort 稳定；真正的洞只有 `id()`、无 `__hash__` 实例的指针哈希、构建路径 | 中高 |
| 5 | **没有度量就没有优化：perf 不可用 + 布局位移单例可达 ±10–17%，比要判的效应大一个量级。** | 本机 `perf_event_paranoid=4`，checkall --perf 12/12 MISSING [实测]；ra-opt 文档记录的布局位移极端值 | 高 |
| 6 | **长期杠杆是「所有权 ABI + 无环证明 + 表示特化」三件套，但都必须排在判定能力之后。** | 三者都会改 ABI/缓存键/所有权语义，误判即静默 UAF 或静默错值；本仓库历史上最贵的一类 bug 就是「接口/缓存键没跟上」 | 中 |

**一句话**：短期先修尺子（P0），中期吃三块「每分配/每访问」的固定成本（无环→不进链、strided 寻址、字符串构造融合），长期才谈所有权 ABI 与关断 GC。

---

## 1. 框架：性能的五个账本

讨论「消 RC / 消 GC / 消对象」时最容易犯的错，是把它们当成三件独立的事。实际上它们只是**同一笔开销在五个账本之间的转移**。

| 账本 | 计费方式 | 本仓库的实测/结构事实 | 主要受害者 |
|---|---|---|---|
| **记账**（RC/temp/索引） | 每次堆引用赋值 ≈26 条指令（int 版 4 条/轮）；一次 borrow 命中可删 43% 指令 | queue_sim：cleanup 8.2% + inc 4.0% + dec 4.2%；obj_dispatch：dec 64 万次（该用例单次运行） | 对象/容器密集 |
| **表示**（boxing/头/间接） | 32B RC 头 + 指针追逐；但值本身是 64 位裸字、`list[int]` 已是 i64 缓冲 | dict entry 32B、str 40B；「未装箱容器」这件事已经做完 | 分配与缓存 |
| **分配**（malloc/link/GC 记账） | 一次 link+unlink；glibc tcache 一次 malloc ≈40 cycles | link/unlink 曾占 queue_sim profile 7.9%；空转 GC 231 次/程序 | 短命对象 |
| **抽象**（调用/虚调用/迭代器/异常） | 守卫 vcall、内联预算（48 条/12 块/24 位点）、零开销异常表 | obj_dispatch 的方法调用已展开成 3 路 vtable 守卫；self-unroll 让 fib −28% | OO/递归 |
| **时间与确定性**（GC 停顿/触发/启动） | 启动 0.5–0.82ms；GC 触发由分配字节数驱动 | binary_trees/fasta 全程 2.3ms → 启动占 20%+ | 所有短进程 |

关键推论：

1. **账本之间会互相转移。** 消对象把「分配账本」转成「寄存器压力账本」（堆槽提升放行后净亏 5.5% [实测]）；borrow 把「记账账本」转成「编译期分析 + 正确性风险」；NaN-boxing 把「表示账本」转成「热路径分支账本」（Any 密集 +37%~+77% [实测]）。所以**不能只量被消掉的那一项，要量总和**。
2. **同一项优化的收益取决于负载的形态密度。** 这正是 borrow 在 obj_dispatch 上 −43%、在 daily 上 ±0% 的原因，也是「合成 −48.8% / daily ±0%」判负的通用教训。
3. **确定性不是性能的对立面，而是低价实现的前提。** 保守根扫描、全局注册表、GIL、无障碍的批量释放——这些「慢」都源于「实现无法证明安全」。把契约写死（例如环内不跑 `__del__`），才能放心让 GC 更懒、让 RC 更少。

---

## 2. 三份报告的核心（只列结论，论证见原文）

### 2.1 A 组：所有权与内存（消 RC / 消 GC）

- **现状**：槽 owned / load 借用 / 临时栈兜底的所有权约定已经稳定；RC 头 32B；三条分配路径（untracked / leaf / tracked）；GC 只在分配点触发，根是精确的帧记录 + `setjmp` 扫 callee-saved，**不扫整段栈**。
- **头号可做项（P0）**：**静态无环类型 → 分配点走链外（LEAF）**。`list[int]`/`list[str]` 今天仍走 `rc_alloc_ex`，白付 link/unlink；而同机制在标量元组上实测占 queue_sim profile 7.9%。估算 −2%~−8%，3–5 人日，失败模式是**泄漏**（LSan 可抓）而非 UAF。
- **P0'**：整程序无环证明 → 关断循环 GC（`PYADAMAS_GC_DISABLE=1` 今天只停收集、不停链）。估算 −1%~−5%，依赖 P0 的类型格。
- **P1**：Perceus 式 owned/borrowed 形参 + 调用点 move。**只读形参借用已默认开**，留白的是「被调方存起来/返回」的形参（同一引用记 3 次账）。估算 −1%~−3%，4–6 人日，风险在跨模块接口表与 modcache 键。
- **结账**：borrow 判据不再放宽——还差 4 条规则能覆盖 daily 6 个用例，但期望收益 0%；0.844 已经用同一条路做过实验并回退。
- **不做**：deferred/coalescing RC（三条独立理由：头无 spare 字、minor GC 用 `rc>0` 判根会被破坏、`__del__` 时机后移）；弃 RC 换 tracing；GC 阶段 2；48B 头；逃逸分析/栈分配（无 SSA、0 靶子）。

### 2.2 B 组：表示 / 消对象 / 特化与优化器

- **事实修正**：值 = 64 位裸字、无 tag；**`list[int]` 已经是 i64 缓冲，「未装箱容器」早做完了**；容器可零拷贝重解释（`list[int]` 当 `list[unknown]` 传参）；实例字段全是 8B 字；`str` 40B 且 `+24=data` 是 codegen 契约。
- **基础设施**：IR 是「单赋值 vreg + 可变槽」；**没有 use-def 索引、不做 SSA**；因此任何 last-use/逃逸/所有权分析都要每次自建，只能靠形状匹配。这是过去 IVSR 与 BCE 克隆判负的共同根因之一。
- **头号可做项（P1）**：**strided 仿射 BCE**——现有着陆版只认系数 {0,±1}（`src/opt/intloop_bce.cpp:406`），而 nbody 内层 24 个下标是 `7*j+c`，被这一行整批拒掉；这解释了为什么 matmul −25.0%、nqueens −8.9%，而 nbody 只有 −1.1%。nbody 估算 −3%~−8%，1.5–2 人日，**不改槽/不改活跃性**（这正是前两次判负的死因）。
- **P1**：复合寻址（`base[K*IV+off]` 折进寻址模式）；字符串构造链融合（wordfreq 每轮 2 次 str 分配，估算 −5%~−10%）。
- **判负根因**：IVSR/BCE 克隆不是「算法错」，而是 (a) 没有收益模型、(b) 克隆共享槽 → 活跃区间拉长 → 线性扫描把热槽挤出寄存器、(c) 无 use-def 只能形状匹配。修 (b) 值 3–4 人日，是后续所有版本化/克隆类变换的前置。
- **结论**：12 基准上「消对象」几乎没有靶子；逃逸分析/SROA/栈分配/arena/字段重排/SSO/驻留表/跨模块单态化全部进「不做」。

### 2.3 C 组：确定性 / 后端与 ABI / 分配器 / 度量

- **确定性现状（逐项核过）**：dict/set 迭代=插入序；str/int/float 哈希无进程种子（代价是无 collision-DoS 防护）；无 FMA（产物 `as`/`cc -O0`）；GC 对输出不可见（不跑 `__del__`、无 weakref）；TimSort 稳定。**唯一「同输入不同输出」的出口是 `id()` 与无 `__hash__` 实例的指针哈希**（跨进程随 ASLR 变，但不影响 dict 输出序）。
- **构建不可复现的两处**：汇编 `.file` 发绝对路径；modcache 键不含编译器版本 → A/B 必须 `--rebuild`。
- **度量（P0）**：四层判据——A/A 空对照 → asm 逐字节 → 指令多重集/size（分离布局位移）→ callgrind Ir/D1/LL miss → 绑核墙钟 min+median 同号。callgrind 已在本机探通（`/bin/true` → I refs 149,795，两次一致）。
- **P1 收益**：callee-saved shrink-wrapping（fib 在 5 个提升寄存器下 push 占 27%、pop 15%；本仓库 `rsp` 全程不动，所以必须做「帧内 save 槽 + CFI」而不是真 push/pop）；`--static` 产物链接（启动 0.5–0.8ms，小基准占 20%+）。
- **GC 的判决**：不要做更低延迟的 GC。增量/后台线程的代价是 −32%~−52% / 再 −24%，且 §9 数据显示墙钟差由 **cache miss（433K→1.92M）而非指令数（+5.7%）** 解释——这是内存系统问题，换算法救不回来。
- **不做**：自建 size-class/bump arena（池化实测 +1.3% 更慢）、PGO/BOLT（无 profile 通路）、tail call（traceback 深度可观测）、48B 头、`-march=native`。

---

## 3. 事实修正：按过期文档决策会走错路

| 过期说法 | 今天的事实 | 出处 |
|---|---|---|
| 「RC 头 64 字节」 | **32 字节**（0.695 起，`_Static_assert` 锁死）；`docs/index.md` 术语表与 `docs/mem-rc-header.md` 的 64B/48B 讨论已过时 | `runtime/rt_internal.h:500-544` |
| 「边界检查消除已判负」 | 判负的是 0.265 的 **ranged versioning**（外提+redirect 混用）；**仿射 BCE 已落地且默认开**（matmul −25%、nqueens −8.9%） | `docs/intloop-design.md:167-181` |
| 「未装箱容器是待办」 | `list[int]`/`list[float]` 已经是 i64/f64 缓冲；剩下的是**容器元数据/链**，不是元素装箱 | `docs/nan-boxing-design.md:759-764` |
| 「borrow 还差几条规则就默认化」 | 差 4 条规则，能覆盖 daily 6 个用例，但期望收益 0%；0.844 已实测并回退 | `docs/borrow-loop-design.md:186-194` |
| 「12 基准是对象密集负载」 | 10/12 容器字面量 ≤3、只有 1 个类、0 个 `.items()`；对象密集靶子在 daily B/C 类 | 本报告统计（可复核） |
| 「`--fast-math` 会改浮点语义」 | **空实现**，只进 manifest/缓存键 | `src/main.cpp:571` |

---

## 4. 推荐路线

### 4.0 P0（第 1 周，串行，约 5–7 人日）——先把尺子造出来

| 步 | 内容 | 人日 | 验收 |
|---|---|---|---|
| P0-1 | 度量链 v2：`callgrind` 差分 Ir + 指令多重集 + A/A 空对照 + 绑核 min/median；脚本入库（`tools/irbench.sh`） | 1–3 | 同一二进制两次 Ir 差 0；12 基准 Ir 基线入库 |
| P0-2 | 确定性回归：`tests/determinism.sh`（5 次重复 + `id()`/指针泄漏反证）+ 契约写进 `docs/runtime.md` | 1 | 5 次输出逐字节相同；反证用例能抓到故意引入的地址泄漏 |
| P0-3 | 基线重结账：12 基准 + 44 daily 的 Ir / 分配次数 / RC inc-dec / GC 次数 / 峰值 RSS | 1 | 一张可复现的表，替代已死的 `instructions:u` |
| P0-4 | pass 有效性审计：`PYADAMAS_OPT_STATS` 指纹给出 BCE/内联/LICM 的命中函数数；0 命中必须有证据 | 0.5 | 每个门控 pass 都有命中数 |

**为什么 P0 必须第一**：本仓库布局位移单例可达 ±10–17%，比大多数待判效应（3–8%）大；没有 A/A 空对照与指令多重集，「变快了」和「代码挪了 16 字节」分不开。这也是 borrow 的 d6 +1~2% 至今无法解释的原因。

### 4.1 P1（第 2–5 周，三条线可并行，约 12–18 人日）——吃「每分配/每访问」的固定成本

| 线 | 项 | 人日 | 估算收益 | 验收 | 回退条件 |
|---|---|---|---|---|---|
| A | **无环类型 → LEAF 分配**（list/dict/tuple；写入点 `pa_rc_track` 保底） | 3–5 | −2%~−8% | `rc_link` 计数在 `list[int]` 合成例降为 0；ASan/LSan 0；12 基准 asm 必变且输出一致 | 任一 UAF/错值 → 立即回退 |
| A | **整程序无环 → 关断循环 GC** | 1.5–2 | −1%~−5% | 判定器误判 0（binary_trees 的 Node 必须判有环）；峰值 RSS 不涨 | 误判 → 只保留判定器，不真关 |
| B | **strided BCE**（系数域 {0,±1} → 任意常量 K） | 1.5–2 | nbody −3%~−8% | nbody Ir −3%；matmul/spectral 不退化；asm 差异仅 nbody | Ir 降 <1% 或任一退化 >1% → 撤 |
| B | **复合寻址**（`+const` 折进寻址模式） | 1–1.5 | nbody 再 −2% | 同上；`LOOP_OPT=0` 时 12 基准 asm 逐字节不变 | 同上 |
| B | **字符串构造链融合**（窄版先行：`ConstStr + str(int)`） | 1–4 | wordfreq −5%~−10% | wordfreq Ir −5%；str_build 不退化 | <3% → 停（说明成本在 dict 探测） |
| C | **callee-saved shrink-wrapping**（帧内 save 槽 + CFI，不真 push/pop） | 4–6 | fib 3%~6%，聚合 ≈0.3% | CFI/异常展开测试全绿；fib Ir 下降 | 任一 LP 爆炸 → 撤 |
| C | **`--static` 产物档（opt-in）** | 2–3 | 小基准 6%~15%，12 基准合计 0.3%~0.7% | 纯墙钟可判；dlopen/cffi/NSS 用例显式 SKIP | 不进 `-O3` 默认 |

**排序理由**：A 线是**唯一不依赖形态密度**的每分配成本；B 线是**唯一在 12 基准单例上估算 >5%** 且未判负的项；C 线收益小但风险隔离、可用于验证度量链。

### 4.2 P2（季度，按需，不排期）——结构性能力

| 项 | 人日 | 前置 | 说明 |
|---|---|---|---|
| Perceus ownership 位（先模块内） | 4–6 | P0-3 | 跨模块留到 P1 兑现后再评估；接口位必须进 modcache 键 |
| `gc` 模块（collect/disable/enable/set_threshold/stats） | 2–3 | P0-2 契约 | 先只做 `stats`/`collect`；`disable` 等契约写死后再开 |
| 副本槽消歧 + 活跃区间工具 | 3–4 | P0-4 | 解锁所有版本化/克隆类变换（含 D6 分配复用、D8 data 装载） |
| 构建可复现（去绝对路径、缓存键补编译器版本） | 1–2 | — | 属正确性/工程卫生，不是性能 |
| 32B 头 + 内联缓冲的 cache-line 代价（只测不改） | 1 | P0-1 | 决定要不要再动头，而不是先动头 |

---

## 5. 立项门槛与验收协议（硬规则）

1. **收益门槛**：命中 ≥1 个 12 基准单例 **≥3% Ir**，或 daily 44 案聚合 **≥2% 且 p25 同向**。不满足者只能作为「机制建设」立项，且必须写清「解锁谁」。
2. **四层判据**（缺一层不算结账）：
   - L0 **A/A 空对照**：同一二进制跑两侧，噪声带先量出来；
   - L1 **asm 逐字节**：flag-off 必须与基线相同；flag-on 的差异必须能用函数名清单解释；
   - L2 **指令多重集/size**：分离「真的少了指令」与「布局位移」；
   - L3 **callgrind Ir**（必要时 D1/LL miss）：唯一能判 1–3% 的口径；
   - L4 **绑核墙钟** min + median：只声明 ≥5% 的效应，<5% 一律写「噪声内，不作结论」。
3. **Ir 降而墙钟不降 ⇒ 立即停**，归因 cache/branch，不再追。
4. **动 runtime 内存路径**：全量 ASan + LSan + 13/174 钉子；**动 codegen**：difftest 必跑。
5. **负结论也入库**：写清口径、前置条件、重审触发条件（沿用 `docs/experiment-switches.md` 的纪律）。

---

## 6. 明确不做（三组一致同意）

| 方向 | 为什么不做 |
|---|---|
| 弃 RC 换 tracing GC | RC 不是普遍性大头；且毁 `__del__` 与确定性析构 |
| deferred / coalescing RC（Bacon–Rajan、RCimmix、Ulterior） | 头无 spare 字；minor GC 用 `rc>0` 判根会被破坏；`__del__` 时机后移 |
| GC 阶段 2 / 后台标记 / 增量标记默认开 | −24% / −32%~−52%，根因是 cache miss 而非指令数 |
| 48B RC 头 | RSS 只 −6.7%（验收线 8%）；`marked` 高位存 young 下标，压 u16 会静默 UAF |
| borrow 判据再放宽 | 0.844 已实测 daily ±0% 并回退；继续加规则的天花板 −0.1%~−1% |
| 逃逸分析 / SROA / 栈分配 / arena | 12 基准 0 靶子；无 SSA/无 use-def；栈对象进入 RC/unknown 域即崩 |
| 字段重排 / 结构体打包 | 实例字段全是 8B 字，没有 padding 可省；改布局=改 ABI |
| SSO 扩容 / 字符串驻留表 | `+24=data` 是 codegen 契约；str 成本主体是 RC 不是字节；驻留不省分配 |
| 跨模块内联 / 单态化 / ThinLTO | 接口只有签名没有函数体；要 bump ABI + 全量缓存失效；估算 10+ 人日换 daily 1–3% |
| CHA/RTA 全程序去虚拟化、sealed/final 默认 | 分别编译无全程序视图；Python 类可运行期改，必须按 vtable 实际地址守卫 |
| 循环展开 / peeling、同块 load 去重 | 本仓库对布局位移极敏感，三次记录 +8~10% 回归；bit2 已判负 |
| 自建 size-class/bump 分配器 | 池化实测 +1.3% 更慢；glibc tcache ≈40 cycles |
| PGO/BOLT、`-march=native`、tail call | 无 profile 通路；改变浮点/栈语义；traceback 深度可观测 |
| 批量 dec + 永生检查、SSA/图着色/块级分裂 | 已在「明确不做」清单 |

---

## 7. 需要 owner 拍板的 8 个决定（附建议）

| # | 决策 | 建议 |
|---|---|---|
| 1 | 性能验收是否用「callgrind Ir + 确定性计数 + 四层判据」替代已死的 `instructions:u`？ | **接受**。否则所有 <5% 的结论不可判，等于放弃这条线 |
| 2 | 立项门槛是否写死为「≥3% Ir 单例 / ≥2% daily」？ | **写死**；机制项豁免但必须写「解锁谁」 |
| 3 | borrow 是否结账？是否下放 `-O2`？ | **结账，保持 `-O3` opt-in**；d6 的 +1~2% 未解释，不下放 |
| 4 | `__del__` 语义债：写死契约还是追平 CPython？ | **写死**（环内不执行、抛异常 abort）+ 6 条钉子；追平需 ≥1 人月且重做清扫器可重入性 |
| 5 | 跨模块 ownership ABI 是否现在动？ | **先只做模块内**，跨模块等 P1 兑现后再评估 |
| 6 | `--static` 是否进产物档？ | **只做 opt-in**，不进 `-O3`；代价是 dlopen/cffi/NSS |
| 7 | 是否新增 stdlib `gc` 模块？ | **P2，先只做 `stats`/`collect`**；`disable` 等契约写死后再开 |
| 8 | nbody 的后端一半（lane 映射/regalloc）与 B 组是否一起排？ | **先单独做 D1/D2**（1.5–2 人日，收益独立成立）；后端另立，不要捆在一起 |

---

## 8. 理论索引：三张全景表 + 本仓库未采用的技术

三份子报告的 §2 是**穷举式全景表**（技术名 / 出处 / 核心条件 / 落点 / 收益 / 成本 / 风险 / 状态），合计约 100 条：

- [01 §2](01-ownership-rc-gc.md)：RC 消除族（Perceus/FP²、borrow inference、last-use、linear/affine、uniqueness、Swift ARC、ORCA、RCimmix、coalescing、deferred、trial deletion）、复用族（FBIP、drop-reuse、DPS、tail-modulo-cons）、逃逸与栈（escape、SROA、region inference、arena、scope-based reclamation）、循环回收（纯 RC、环绕、acyclicity、弱引用、finalizer）、工程/布局。
- [02 §2](02-representation-objects.md)：消对象族（逃逸、SROA、栈、闭包转换、lambda lifting、defunctionalization）、未装箱容器/字符串族（SoA、SSO、interning、rope、freelist）、特化族（monomorphization、按调用点特化、迭代器去虚拟化、生成器特化、PIC）、去虚拟化族（CHA/RTA/guarded devirt/类型流）、循环与数据流（LICM、IV canonicalization、strength reduction、unrolling、range analysis、ABCD、loop versioning、GVN/CSE/DCE）、融合族（deforestation、stream fusion）、布局族（字段重排、指针压缩、对齐）、编译期求值。
- [03 §2](03-determinism-backend.md)：确定性族（哈希种子、迭代序、GC 触发、浮点收缩、UB、构建可复现、并行归约）、ABI/调用约定（寄存器传参、sret、尾调用、shrink-wrap、red zone、CFI）、指令选择/布局（lea/cmov/setcc、分支布局、对齐、PGO/BOLT、THP、prefetch）、启动/链接（静态链接、PLT/GOT、TLS、page fault）、度量方法学。

**本仓库条件不成立、但值得知道为什么的技术**（避免下次重新讨论）：

| 技术 | 教科书理由 | 本仓库的不成立条件 |
|---|---|---|
| Perceus / FBIP 全量 | RC 可消除 90%+、复用消除分配 | 需要 SSA/use-def 与跨模块所有权 ABI；当前只能做模块内子集 |
| Region inference（Tofte–Talpin） | 按区域批量释放 | 与精确 `__del__` 时机冲突；区域逃逸需全程序 |
| Rust NLL 式借用检查 | 编译期证明别名 | 与 Python 动态语义冲突，等于换语言 |
| deferred RC（Bacon–Rajan） | 把计数移出热路径 | 头无 spare 字；minor GC 判根依赖 `rc>0` |
| CHA/RTA/PGO | 去虚拟化、布局优化 | 分别编译无全程序视图；无 profile 通路 |
| SSA/GVN/ABCD | 精确数据流与边界消除 | 明确不做 SSA；现有 IR 只能形状匹配 |
| Deforestation / stream fusion | 消除中间容器 | 语言无惰性流；迭代器已特化；12 基准 0 靶子 |
| SSO / 字符串驻留 | 省分配、省比较 | `+24=data` 契约；成本主体是 RC；驻留不省分配 |
| Arena / bump | 一次 bump 抵十次 malloc | 精确析构是语言语义；池化实测更慢 |

---

## 9. 如果只做三件事

1. **P0-1 度量链**（1–3 人日）——没有它，后面所有结论都是噪声。
2. **A 线：无环 → LEAF**（3–5 人日）——唯一不依赖形态密度、按「每个分配」计费的固定成本。
3. **B 线：strided BCE**（1.5–2 人日）——唯一在 12 基准单例上估算 >5%、且已站在默认开的验证路径上。

三件合计 6–10 人日，能同时交付：一个可复现的判定体系、一条全局性的分配成本削减、一个 nbody 的可见收益。之后再用 P1 的兑现结果决定是否投入所有权 ABI（4–6 人日）与关断 GC（1.5–2 人日）。
