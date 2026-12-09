# 01 — 所有权与内存：消 RC / 消 GC 的技术全景与落地评估

> 作者：mem（并行子代理 A）；主题：**所有权与内存（消 RC / 消 GC）**。
> 基线：HEAD `78c22ef3`（0.952，工作区 `git status` 干净；委托里提到的在途改动已由该 commit 收编，
> 因此本文所有 `path:line` 以该 commit 为准）。方法：只读 grep/read/git show，**未构建、未跑基准、未改代码**。
> 数字口径：凡标 [实测] 者均有 docs 或源码注释出处；标 **估算（未实测）** 者是我的外推，不要当验收基线。
> 依赖关系：表示/消对象/特化与优化器归 B 组，确定性/后端 ABI/分配器/度量归 C 组；本文只在自己的问题上给结论，
> 跨组依赖处显式标注「依赖 B/C」。

---

## 0. TL;DR（5 条：4 条建议 + 1 条不做）

| # | 做什么 | 预期收益量级 | 成本 | 风险 |
|---|---|---|---|---|
| **P0** | **静态无环类型 → 分配点走链外（LEAF）**：把 `rc_alloc_leaf`/`rc_alloc_untracked` 的判据从「运行时值种类」扩展到「静态类型无环」（`list[str]`、`list[int]`、`dict[str,str]`、`tuple[...]` 等），写入点用 `pa_rc_track` 保底 | 分配密集代码每个容器省一次 `rc_link`+`rc_unlink`+young 记账；**估算 −2%~−8% 墙钟**（同机制在 tuple 上实测占 queue_sim profile 7.9%，见 §1.3） | 3–5 人日 | 中低。失败模式是**泄漏**（可被 LSan 抓），不是 UAF；必须保持 `rc_index` 可见性（LEAF 而非 UNTRACKED），否则复现 0.952 的三连 unknown 探针 bug |
| **P0'** | **整程序无环证明 → 关断循环 GC**（含跳过 `rc_link`）：扩展现有 `ir_module_can_skip_index_maint` 的白名单谓词，入口发射 `pa_disable_cycle_gc()` | 无环程序：GC 从「空转」变「零次」；每个容器省链操作。**估算 −1%~−5%**，大堆长驻程序更大 | 1.5–2 人日（依赖 P0 的类型格） | 中。误判 = 无界泄漏；LSan + 峰值 RSS 红线（2.2MB，`docs/next-round-plan.md:1716`）可兜 |
| **P1** | **Perceus 式 owned/borrowed 形参 + 调用点 move（last-use）**：把现有 `finalize_param_borrows`（只读形参）升级为「接口位 + 消费型实参转移」 | 调用密集代码每次调用省 1–2 次 RC 记账；**估算 −1%~−3%**，obj_dispatch 类对象密集更高 | 4–6 人日（含接口表） | 高：跨模块 ABI 与 modcache 失效面；间接调用目标未知时必须保守 |
| **P2** | **`rc==1` 原地更新的泛化**（append/extend/slice-assign/dict bump，不止字符串与 list 后缀） | 合成微基准大（STR_IADD −86% 指令），**daily 语料实测 ±0**（`docs/experiment-switches.md:19-20`） | 2–3 人日/形态 | 中；已有两次「合成赢、daily 平」的判负，必须先过 daily 判据再投入 |
| **不做** | deferred RC（Bacon–Rajan）/ 弃 RC 换 tracing / GC 阶段 2 / 48B 头 / borrow 判据再放宽 / 逃逸分析栈分配 | — | — | 见 §5，逐条给了理由与出处 |

一句话结论：**RC/GC 这条线上，唯一还没被吃干净、且是「每个分配」量级的杠杆，是「无环 ⇒ 不进链」的静态化**；
其余方向要么已判负，要么收益只存在于合成用例里。

---

## 1. 现状事实（带证据）

### 1.1 所有权约定：已经是「槽 owned / load 借用 / 临时栈兜底」

`src/lower/impl_rc.h:6-12` 写死了约定：

```
槽 / 全局 / 字段 / 列表元素 持有引用；
load / field.get / list.get 只是借用，不增加计数；
每个新堆值产生时带 rc=1 进临时栈，语句边界统一清理。
```

例外只有三处，都已落地：

- **只读形参借用**：`finalize_param_borrows()`（`src/lower/impl_slots.cpp:379-480`）在降级完成后删掉入口 `inc` 与出口 `dec`，并把 `slot_owned=false`（异常展开不再释放该槽）。默认开，不门控。
- **循环变量借用（BORROW_OPT）**：`finalize_borrow_slots()`（`src/lower/borrow.cpp:833-868`）在降级后、opt 前跑；门控 `PYADAMAS_BORROW_OPT`（默认关，`-O3` 开）。
- **fresh 值直接转移**：`move_fresh()`（`impl_rc.h:31-46`）与 `own_return_value()`（`impl_slots.cpp:250-264`）用 `rc_temp_take` 把临时栈那份所有权直接交给槽/调用方，不额外 inc。

语句/循环边界的 `RcMark`/`RcCleanup` 在「净 push 为 0」时被降级期直接删除（`src/lower/stmt.cpp:296-299`、`stmt_for.cpp:335`、`:696`），
所以整数语句与 `impl_rc.h:39-43` 描述的「push 后立刻 take」形状**已经没有记账残留**——这一点很重要，
它把「消除临时栈」这个看似便宜的方向提前关掉了（见 §5）。

### 1.2 对象头与三种分配路径

`PyAdamasRc` 32B（`runtime/rt_internal.h:500-509`，`_Static_assert` 在 `:544`）：`next/prev`(16) + `rc`/`size`(u32×2) + `kind`/`marked`/`pad`(u16) + `young_idx`(u32)。`rc==0x80000000` 是永生哨兵（`:539`），
静态字面量不进链。`pad` 已被 owner-M 占用（0.883/0.902），**没有 spare 字**给「延迟计数」——这一条直接封死了 deferred RC 的低成本实现（§3.2）。

三条分配路径（`runtime/rt_core.c:2466-2532`）：

| 路径 | 条件 | 进 GC 链 | 进索引 | 现状调用方 |
|---|---|---|---|---|
| `rc_alloc_untracked_ex` | 调用方保证**无出边** | 否 | 是（0.952 起，见 `:2472-2480`） | 标量元组（`rt_list.c:277`）、exact-RC 的 str（`:2481`） |
| `rc_alloc_leaf` | 出边只指向叶子/标量 | **否**（LEAF 位） | 是 | `dict[str, 标量]`（`rt_dict.c:496-503`） |
| `rc_alloc_ex` | 其余 | 是 | 是 | **所有 list**（`rt_list.c:203/212/218`、`:247`） |

注意最后一行的粗体：**`list[int]` / `list[str]` 今天是 standard tracked**，尽管 `list_destroy` 对 kind 0 立即返回（`rt_list.c:150-153`）、
它们永远不可能成环。这正是 P0 要补的口子。

「链外」的正确性不变量已经写在 `docs/runtime.md:1083-1087`：untracked 对象无出边（或出边只指向同样 untracked 的叶子），因此不可能参与引用环；
**形状变化时必须 `pa_rc_track` 重新入链**——`pa_list_prep` 已经这么做了（`rt_list.c:318-327`：kind 0 → 2 时 `pa_rc_track(l)`）。

### 1.3 「链」的成本是实测过的

| 证据 | 数字 | 出处 |
|---|---|---|
| 标量元组改 untracked 后 | `rc_link`/`rc_unlink` 合计占 profile **7.9%**（queue_sim） | `runtime/rt_list.c:263-271` 注释 |
| 索引维护（非链）在 bench_rc_gen | 22ms / 102ms，关闭后省下 | `runtime/rt_core.c:3877-3878` |
| 一次堆引用赋值（`y = x`, list） | 比 int 版多 **≈26 条指令/次**，其中 inc/dec 快路径 5–6 条，其余是 temp push/pop 与零值/永生判断 | `docs/rc-cost-analysis.md:9-18` [实测] |
| RC/临时栈记账在一次 perf 采样里的占比（内联前） | queue_sim：cleanup 8.2% + inc 4.0% + dec 4.2%；str_build：11.4% + 3.0% + 3.7% | `src/backend/call_rc.cpp:87-92` [实测] |
| 空转 GC | queue_sim `gc_runs=231` 而 `gc_freed=0`，全是元组 churn 触发的空收集（注释口径，版本未标） | `runtime/rt_core.c:2516-2518` |

### 1.4 GC 只在分配点触发；环外的世界已经基本不管

触发点与阈值：`docs/runtime.md:1035-1040`（minor 2MB / major 8MB，Go pacer 自适应）。minor 是 trial-deletion，**判根依据是「试减后 rc>0 ⇒ 集合外引用 ⇒ 根」**
（`docs/runtime.md:1044-1047`）。这一条是 deferred RC 的硬阻塞（§3.2）：一旦 `rc` 不再是权威计数，minor 会把活对象当垃圾。

`rc_link` 本身不受 `gc_ready` 门控——即便 `PYADAMAS_GC_DISABLE=1`，链仍被维护（`rt_core.c:2260-2276` 无条件执行）。
所以「关 GC」今天只省收集、不省链；P0' 的价值就在把这两件事一起关掉。

### 1.5 borrow 的覆盖率：不是规则不够，是形态太少

命中面 [实测]：18 基准 3 个（obj_dispatch −32.7% 墙钟 / −43.2% 指令、dict_wordfreq −6.5%、sort_struct −2.6%）；
38 热基准 7 个；`bench/daily` 23 案 5 个（a5_todo_cli/b1/b2/b3/b5），聚合 **−0.1%**（`docs/experiment-switches.md:18`、`docs/borrow-loop-design.md:5,§8`）。

设计文档自己列了负面清单（`borrow-loop-design.md:144-158`）：根在循环内被修改、Class 值（0.474 已对 contained 根放开）、非堆元素、
根来源不是新分配（ListSlice/StrToList/split）、tuple 变量下标、入口全局根、生成器/async。

**关键判断**：daily 语料里 RC 的热点不是「稳定容器 + 只读循环变量」，而是字符串/字典的逐次读写（每次 `str()`/`split`/`d[k]=v` 都产生引用记账）。
所以 5/23 命中仍只有 −0.1%——**继续加 borrow 规则的天花板很低**，这是对「为什么 daily 不动」的最直接解释（详见 §3.9 Q1）。

### 1.6 复用（rc==1 原地）已经试过两次，都是「合成赢、daily 平」

| 实验 | 合成/单例 | 日常语料 | 现状 |
|---|---|---|---|
| `STR_IADD`（`s = s + t` 唯一所有者原地追加） | 累积循环 **−86.1% 指令**，15→7ms | 44 案合计 **−0.01%**；命中案 b1 −1.07%、c1 −0.49% | 默认关，`-O3` 开（`experiment-switches.md:19`） |
| `LIST_SUFFIX`（唯一持有者 list 后缀原地收缩） | queue_sim 指令 **−33.4%**（1.532B→1.020B）、墙钟 **1.5–1.6×**（R14 连带删每轮空表 prologue 后） | 12 基准 O2 合计 ±25 Ir（0 命中）；realistic 仅 queue_sim 命中，其余 ±100 Ir | **R14 起 -O2 默认开**（`PYADAMAS_LIST_SUFFIX=0` 回退；`experiment-switches.md:23`） |

### 1.7 硬约束（语义 / ABI / 正确性）——任何新方案都要先过这几关

| # | 约束 | 证据 | 对新方案的含义 |
|---|---|---|---|
| C1 | **unknown 探针依赖 `rc_index`**：`pa_unknown_is_heap` 在索引关闭/只读时行为不同；0.952 连修三例（`125ddd77`/`90ff6750`/`78c22ef3`） | `rt_core.c:1883-1887`、`:2012-2043`、`rt_list.c:2472-2480` | 「不进链」必须区分 LEAF（索引可见）与 UNTRACKED（不可见）；静态无环对象默认只能走 LEAF |
| C2 | **minor GC 用 `rc>0` 判根** | `docs/runtime.md:1044-1047` | 任何「延迟/合并计数」都会破坏判根 → deferred RC 出局 |
| C3 | **`__del__` 在 RC 归零、`rc_unlink` 之前调用**，且析构中抛异常 = abort（C++ terminate 语义） | `rt_core.c:1343-1347`、`rt_del.c:50-68` | 不能把释放时机批量后移；确定性的承诺是有代价换来的 |
| C4 | **GC 清扫不跑用户代码**，环里的 `__del__` 永不执行 | `docs/runtime.md:1009-1011`（`gc_free_body` 的 `__del__` 只有 RC 路径 `rt_core.c:2768`，在 `pa_rc_dec_slow` 里，不在清扫器里） | 想让环内 `__del__` 跑 = 语义升级，成本高（§5） |
| C5 | **exact-RC / index-readonly 是编译期逐模块判定**，判据极保守（单函数、无 import，`src/ir/ir.cpp:475-500`） | `ir.cpp:460-500` | 任何「整程序」开关都要走同一套证明，且必须能回退 |
| C6 | **峰值 RSS 红线**：6 个 realistic 基准 1.58–1.62MB，超出 2.2MB 视为回归 | `docs/next-round-plan.md:1700-1716` [实测] | 链外化降 RSS；任何「延迟释放」方向直接踩线 |
| C7 | **本机 `perf_event_paranoid=4`**，`instructions:u` 不可用，过去「无回归」实际只有墙钟（噪声 2–3×） | `docs/next-round-plan.md:358` [实测] | 验收必须给不依赖 perf 的判据（§4.4） |

---

## 2. 理论全景表

状态列：**已有**（在树里且默认生效）/ **已试判负** / **未试** / **不做**（§5 给理由）。收益列除标注外均为量级判断。

### 2.1 RC 消除族（elision）

| 技术（原名） | 出处 / 代表实现 | 核心条件 | pyadamas 落点 | 预期收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| Perceus drop-guided RC | Koka，PLDI'21 | owned/borrowed 可推、drop 位置可判 | `impl_rc.h` 约定 + `impl_slots.cpp` | 高（对象密集 −40% 量级） | 高 | 中 | 部分已有 |
| Borrow inference（形参） | Koka / Lean | 形参只读 | `finalize_param_borrows`（默认开） | 已兑现 | — | 低 | **已有** |
| Owned param + call-site move | Swift SIL `@owned` | 调用点知道实参 last use | 接口表加 ownership 位 | 中 | 中高 | 中 | **未试**（§3.3） |
| Last-use RC elision | Swift ARC、Lobster | 活跃性分析 | 无 SSA，只能做槽级 | 中 | 高 | 中 | 未试 |
| Copy elision / return move | C++ RVO | 返回新分配 | `own_return_value`（fresh move） | 已兑现 | — | 低 | **已有** |
| Linear / affine types | Linear Haskell | 语言层 | 无（Python 语法） | — | — | — | 不做 |
| Uniqueness types | Clean | 语言层 | 无 | — | — | — | 不做 |
| Rust NLL borrowck | rustc | 编译期别名检查、无 RC | 与 Python 语义冲突 | — | — | — | 不做 |
| Vale generational refs | Vale | 句柄+代际 | 需改表示（依赖 B） | — | — | — | 不做 |
| Lobster 编译期 RC | Lobster | 全程序生命周期 | 分别编译阻碍 | 低 | 高 | 高 | 不做 |
| Swift ARC 优化 | swiftc | SIL ownership 验证 | 只借思想 | — | — | — | 仅参考 |
| Pony ORCA | Clebsch'17 | actor 隔离 + 分布式 RC | 无 actor | — | — | — | 不做 |
| RCimmix | Shahriyar'13 | 合并计数 + 缓冲 | 与 C2 冲突 | 中 | 高 | 高 | 不做 |
| Coalescing / deferred RC | Bacon–Rajan，ECOOP'01 | safepoint flush | 头无 spare 字（`pad`=owner M）、C2 | 中 | 高 | 极高 | **不做**（§3.2） |
| Ulterior RC | Blackburn–McKinley'03 | 分代 + 延迟计数 | 已有分代 | 低 | 高 | 高 | 不做 |
| Trial deletion（环检测） | Bacon–Rajan / CPython | 试减 + 复算 | minor GC 已用 | 已兑现 | — | — | **已有** |
| 借用临时值（temp stack 免计数） | 本仓库 | 语句边界 | `rt_core.c:2835-2886` | 已兑现 | — | — | **已有** |
| 批量 dec | 本仓库 | 元素全为堆 | `pa_rc_dec_heap_batch`（`:2793`） | 已兑现 | — | — | **已有** |
| 永生对象 | CPython 3.12 immortal | 静态字面量 | `rc=0x80000000` | 已兑现 | — | — | **已有** |
| 字符串/浮点盒池化 | 本仓库 | 同尺寸 free list | `str_pool_put` / `float_box_pool_put` | 已兑现 | — | — | **已有** |

### 2.2 复用族（比消除更赚）

| 技术 | 出处 | 核心条件 | 落点 | 收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| `rc==1` 原地更新 | 本仓库 | 唯一持有者 | `str_iadd.cpp`、`list_suffix.cpp` | 合成 −86%，daily ±0 | 已付 | 中 | **已试判负（daily 口径）** |
| FBIP | FP²，ICFP'23 | drop-reuse 配对 | 需构造器复用（`MakeList`/`StructNew`） | 中 | 高 | 中 | 未试 |
| Drop-reuse / match-reuse | Perceus §5 | 形状匹配 + 已知构造器 | IR 无构造器身份 | 低 | 高 | 中 | 未试 |
| DPS（destination-passing） | 经典 | 目标位置可静态确定 | 容器字面量、`append` 链 | 中 | 中 | 中 | 未试 |
| Tail-modulo-cons | Prolog / 函数式 | 尾递归 + 构造 | 无 | — | — | — | 不做 |
| 字符串 builder / rope | Java/Go | 显式 builder 或树形串 | `"".join`、`+=` 链 | 中（字符串密集 daily） | 中 | 中 | 部分试过（STR_IADD） |
| Copy-on-write 触发点 | Swift COW | 多引用才复制 | 当前赋值即共享，无 CoW | — | — | — | 不做（语义变化） |

### 2.3 逃逸与栈

| 技术 | 出处 | 核心条件 | 落点 | 收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| Escape analysis | Choi'99 / Blanchet'98 | 无逃逸 | 无 SSA；堆槽提升已判负 | 低 | 高 | 高 | 不做 |
| Scalar replacement | 同上 | 字段可拆散 | 同上 | — | — | — | 不做 |
| Stack allocation | 同上 | 全生命周期在帧内 | 帧布局固定 + GC 根 | — | — | — | 不做 |
| Region inference | Tofte–Talpin / MLKit | 全程序 region | 分别编译 + 动态语义 | — | — | — | 不做 |
| Arena / zone | LLVM/Apache | 生命周期成组 | 无语言支持 | 低 | 高 | 高 | 不做 |
| 闭包环境扁平化 | closure conversion | 捕获集静态可知 | `lower` 里 env 是 list | 低 | 中 | 中 | 可做（小，§3.11） |

### 2.4 循环与回收

| 技术 | 出处 | 核心条件 | 落点 | 收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| **无环类型分析** | Swift/OCaml 经验；「不可变 ⇒ 无环」见 Okasaki | 类型格 + 无动态属性 | `typecheck` + `rc_alloc_leaf` | 中高 | 中 | 中（泄漏） | **未试 ★P0** |
| **整程序无环 ⇒ 关 GC** | 同上 | 同 + 无 unknown/生成器 | `ir_module_can_skip_index_maint` 扩展 | 中 | 低 | 中 | **未试 ★P0'** |
| 弱引用 / 断环 | CPython weakref、OCaml Ephemeron | 语言 API | 无 | 低 | 高 | 中 | 本轮不做 |
| finalizer 顺序契约 | — | 显式文档 + 钉子 | `__del__` 已有 | 语义止血 | 低 | 中 | 部分已有（§3.12） |
| 分代假设 | 已有 | young/old | `young_buf` | 已兑现 | — | — | **已有** |
| GC 只在分配点 / safepoint | 已有 | `rc_alloc` 驱动 | `gc_need_check` | 已兑现 | — | — | **已有** |
| 增量标记（Yuasa+Dijkstra） | Go / 本仓库 0.700 | 屏障全覆盖 | `gc_incr_step` | **负** −32%~−52% | 已付 | 高 | **已试判负** |
| 后台标记线程 | Go / 本仓库 0.705 | 线程安全边界 | `PYADAMAS_GC_THREAD` | **负** −24% | 已付 | 高 | **已试判负** |
| Go pacer | Go | 标记预算闭环 | 已有 | 已兑现 | — | — | **已有** |
| 环内 `__del__` | CPython | 清扫期跑用户代码 | `gc_free_body` 不跑 | 语义对齐 | 中高 | 高 | 不做（§5） |

### 2.5 工程 / 布局（与 B/C 组交界）

| 技术 | 出处 | 核心条件 | 落点 | 收益 | 成本 | 风险 | 状态 |
|---|---|---|---|---|---|---|---|
| RC 头 48B | 本仓库 0.6xx | — | — | **判负**（两处硬冲突） | — | — | **已试判负** |
| RC 头 32B | 本仓库 0.695 | dtor/release 表化 | `rt_internal.h:497-509` | RSS −16.6% | 已付 | — | **已有** |
| 池 / freelist | 本仓库 | 同 kind 同尺寸 | `list_inline_pool` 等 | 已兑现 | — | — | **已有** |
| 尺寸类分配器 | tcmalloc/jemalloc | 外部 malloc | — | 低 | 高 | 中 | 依赖 C |
| 指针压缩 | JVM compressed oops | 32 位偏移 | 需改表示 | 中（RSS） | 高 | 高 | 依赖 B |
| SSO 小串 | 本仓库 | 短串 | `str_alloc_raw` SSO | 已兑现 | — | — | **已有** |

---

## 3. 逐项可行性分析（12 项）

### 3.1 ★P0 静态无环类型 → 分配点走链外（LEAF）

**现状证据**。`rc_leaf_untracked`（`rt_core.c:1356-1367`）只认 str / CPYFLOAT / RANGE / STRUCT / 无 dtor 实例；
`rc_alloc_leaf` 只有 `dict[str, 标量]` 一个调用方（`rt_dict.c:501`）；元组只在 `elem_kind==0` 时 untracked（`rt_list.c:276-280`）。
**`pa_list_new(cap, 0)` 仍然 `rc_alloc_ex`**（`rt_list.c:203/212/218`），即 `list[int]`/`list[float]` 白付一次 link/unlink。

**算法要点**。在 typecheck 侧算一个 3 值格（无环 / 未知 / 有环），缓存进 `Type` 或旁表：

```
acyclic(int|float|bool|None|str|bytes|range|struct-of-scalars) = TRUE
acyclic(list[T])   = acyclic(T)          # T 无环 ⇒ 容器不可能被 T 指回
acyclic(tuple[...]) = all acyclic(elem)
acyclic(dict[K,V]|set[K]) = acyclic(K) && acyclic(V)
acyclic(class C)  = C 无动态属性 且 所有字段 acyclic 且 无 __del__ 副作用要求
acyclic(Any|unknown|object|func|generator|closure) = FALSE
```

注意 `list[T]` 那一行的论证：环要求 `list → x → … → list`，而 `x` 的类型是 `T`；`acyclic(T)` 保证 T 的出边闭包不含任何能指回本 list 的容器。
这是「纯函数数据无环」在可变更新的容器上的直接推广（`list` 可变只影响它的**出边集合**，不影响元素类型能指回它这一事实）。

在分配点把结果作为第 3 个参数传给 `pa_list_new`/`pa_dict_new`（`rtfn.def:6`、`:82`），运行时据此选 `rc_alloc_leaf`；
在**写入点**把「值是否无环」也传下去（`pa_list_prep`/`pa_list_store_kind`/`pa_dict_update`），一旦收到非无环值就 `pa_rc_track`。

**为什么这次不同**（对照判负清单）：这不是「新的 RC 方案」，而是把一个已被验证的机制（untracked 元组 / leaf dict）从「运行时值种类」推广到「静态类型」。
同一机制的实测收益是 queue_sim profile 的 7.9%（`rt_list.c:271`）与 22ms/102ms 的索引开销（`rt_core.c:3877`）。

**收益（估算，未实测）**：每个容器分配/释放各一次 `rc_link`/`rc_unlink` + young 记账。按 26 条指令/次量级、分配密集程序 1e6 次容器分配估：
≈2500 万条指令，约 −2%~−6% 墙钟。**对 `list[int]` 为主的计算型基准（matmul/fannkuch/sieve）应落在这一带；对字符串为主的 daily 用例外收益更小。**

**成本**：3–5 人日（类型格 1.5、分配点布线 1、写入点保底 1、回归 1）。
**风险**：① 类型格误判 → 环泄漏（**fail-safe 方向**，LSan 可抓）；② 忘记保底 → 同 ①；③ 必须保持索引可见性（LEAF），否则复现 0.952 的 unknown 探针三连 bug（C1）。

**验证**（不依赖 perf）：
- 新增 counter：`PYADAMAS_RC_STATS=1` 下打印 `rc_link` 调用次数（今天没有这个计数，需加 1 行）——flag-on 期望下降 ≥60% 于 `list[int]` 合成例；
- `PYADAMAS_GC_STATS=1` 的 `set=` 规模下降；
- 全量 ASan `detect_leaks=1` 0 报告（环泄漏的直接探测器）；
- 峰值 RSS ≤ 2.2MB（`next-round-plan.md:1716`）；
- 12 基准 asm 必须**变**（否则说明没命中）+ 输出与 CPython 逐字节一致。

### 3.2 ★P0' 整程序无环 ⇒ 关断循环 GC

**现状证据**：`rc_link` 无条件执行（`rt_core.c:2260-2276`）；`PYADAMAS_GC_DISABLE=1` 只把 `gc_ready=0`（`:3854-3855`），链照样挂。
程序级白名单已有先例：`ir_module_can_skip_index_maint`（`src/ir/ir.cpp:475-500`）用「单函数 + 无 import + 全局类型受限」把 45 个历史失败案例挡在外面。

**算法**：全程序做一次 §3.1 的格计算；额外要求（沿用现有保守口径）：无生成器/协程、无闭包捕获环、无 `unknown` 流入容器元素、
无动态属性类、无 `GlobalAddr`/extern 写。满足则入口发射 `pa_disable_cycle_gc()`（新 rune，与 `pa_disable_unknown_index` 同形），
令 `gc_ready=0` **且** 所有分配走 untracked/LEAF。

**收益（估算）**：省掉每个容器的链维护 + 全部收集。对「大堆长驻」程序（数据 > 8MB）省掉 major；对 12 基准这种 1.6MB 的规模本来就不触发，收益主要是链操作。

**成本**：1.5–2 人日（依赖 §3.1 的格）。**风险**：误判 = 无界泄漏。**回退**：env `PYADAMAS_GC_NO_CYCLES=0` 强制回旧路径；默认可以「先只对 `-O3` 开」。

**最小可信实验（≤1 人日）**：只做判定器 + 打日志（`PYADAMAS_GC_STATS` 首行打印 `no_cycles=1/0`），不真的关 GC；
对 12 基准 + 44 daily 跑一遍，人工核对「声称无环」的程序里确实没有 `a.append(a)`/树形结构。**判据：误判 0**。

### 3.3 P1 Perceus owned/borrowed 形参 + 调用点 move

**现状**：形参 owned（`inc_params`，`impl_rc.h:281-295`）+ 只读形参借用（默认开）。留白的正是「被调方要存起来/返回」的形参：
调用点 inc → 入口 inc → 存容器再 inc → 出口 dec，**同一份引用被记 3 次账**。

**算法**（Perceus §3 borrow inference 的简化版）：对每个形参加一个位 `owned|borrowed`，不动点求解：

```
param owned  ⇔ 被调方 store/return/放进容器/传给 owned 形参
param borrowed ⇔ 只读（现有 read_only 判据即可）
调用点：owned 实参 → 若 fresh 或 last-use 则 move（不 inc），否则 inc
```

**落点**：`finalize_param_borrows` 升级为 `finalize_param_ownership`；`emit_call` 在 `call.cpp` 里查被调方签名位；
接口编码在 `src/ir/module.cpp` 的函数签名串（**这是 ABI 变更**，`docs/module-hole-abi.md` 的口径要同步）。

**收益（估算，未实测）**：每次「存参」调用省 1–2 次记账；对象密集 + 调用密集代码 −1%~−3%。**成本**：4–6 人日（含接口表与缓存键）。
**风险**：① 间接调用/虚调用目标未知 → 必须退回「全 inc」；② 接口位忘了进 modcache 键 → 旧缓存配新语义 = 静默错值（这个仓库被这条坑过多次）；③ `last-use` 判据在没有 SSA 的情况下只能做「槽在本块内不再被读」。

**最小可信实验（≤1 人日）**：只做**模块内**（不导出）函数的 ownership 位 + move，用 `PYADAMAS_RC_STATS` 的 `inc` 计数验证下降，不碰接口表。

### 3.4 P1b 调用点 last-use 转移（不改进 ABI 的先行版）

只对「实参是本地槽 + 该槽在本基本块之后再无 `LoadSlot` + 槽类型为堆」这三条同时成立的调用点，把 `rc_inc(arg)` 删掉并把槽标记为已移交（出口不再 dec）。
不需要接口位：被调方仍按 owned 处理（它自己 inc）。**收益更小（只省调用方那一次 inc）**，但**零 ABI 风险**，可以作为 §3.3 的探路石。
成本 1–2 人日。风险：漏判「之后再无读」= UAF，必须 fail-closed + ASan 钉子（`13_gc`/`174`/`92_exc_inline_rc`）。

### 3.5 borrow 判据再放宽（dict/set 根、tuple 变量下标、`del s`）——不建议

逐条对照 `borrow.cpp` 的失败点：

| 缺的规则 | 挡住的形态 | 能覆盖的 daily 用例 | 判断 |
|---|---|---|---|
| 根来源放宽到 `ListSlice/StrToList/DictKeys/split` | `row = table[1:]`、`words = text.split()` | c1、b4、a2 | **0.844 已实测并回退**：合成 −48.8%、daily ±0%（`borrow-loop-design.md:186-194`）。同一条路不要走第二遍 |
| dict/set 根（`DictGet`/`DictKeyAt` 借用） | `for k in d:` + 只读 | c2/c4 | 需要「键不被替换/删除」的分析，复杂度高于收益（`design §7.3`） |
| 根在循环内 append-only | queue_sim / fasta / c1 | 3 个 | queue_sim 实际伴随 `pending = rest` 重赋值，细化后仍不命中（`§7.4`）；0.474 已对 PrivateGlobal 放开 append |
| tuple 变量下标 / unknown 槽 | `t[i%3]` | 少量 | v1 只做已知堆类型；unknown 域历史洞多（`§7.2`） |
| `del s` / `s=None` / `s=s` | — | 少量 | 形状失配是**安全设计**，不是缺陷 |

结论：**这一族的天花板是 −0.1% 到 −1%，不值得再投入**。把它记为「已结账」。

### 3.6 P2 `rc==1` 原地更新的泛化（append/extend/slice-assign/dict bump）

现有 `STR_IADD`/`LIST_SUFFIX` 都是「唯一持有者 + 特定形状」。可推广的形态：`l.append(x)` 且 `l` 的唯一引用在本槽、容量够 → 免 capacity 检查与 `heap_bits` 位图写；`d[k] = v` 且键已存在且类型相同 → 免查找后的插入路径。
**风险**：`rc==1` 的判定必须含「没有别名存活」，而别名可能在 GC 临时栈/帧借出槽里——现有两例都靠「槽级唯一持有」静态判定，没有运行时检查，推广时必须证明同样强。
**收益**：daily 期望 ≤1%（因为 `STR_IADD` 已经证明这个形状在 daily 里不热）。**优先级低，放在 P0/P1 之后**。

### 3.7 不做：deferred RC / coalescing RC

三条独立理由，任何一条都足以否决：
1. **C2**：minor GC 把「试减后 rc>0」当外部根（`docs/runtime.md:1044-1047`）。延迟计数会系统性低估计数 → 活对象被当垃圾 → 误收活对象（比泄漏严重得多）。
2. **头没有 spare 字**：`pad` 是 owner-M（`runtime/rt_internal.h:507` 注释 + 0.883/0.902），`young_idx` 是新生代下标（缩小会让 `young_del` 回绕 → 静默 UAF，`docs/mem-rc-header.md:35-45` 已论证过同类）。
3. **C3**：`__del__` 的时机承诺会被推迟——这正是 0.843 否决「弃 RC」的同一条理由。

### 3.8 不做：弃 RC 换 tracing / GC 阶段 2

已结账：`docs/rc-cost-analysis.md:45-53`（RC 不是普遍性大头、弃 RC 毁 `__del__`）；
`docs/concurrent-cycle-gc-design.md:§9`（阶段 2 慢 24%，归因保守扫描 + 跨核 miss，不是可优化项）。

### 3.9 必答五问（直接回答）

**Q1：BORROW_OPT 只覆盖 3/12，具体缺哪几类模式？加 X 条规则能覆盖 daily 的哪几个用例？**

缺的规则与能覆盖的用例见 §3.5 的表。但更重要的结论是：**加了也不会有收益**。
- 5/23 命中（a5/b1/b2/b3/b5）聚合仍 −0.1%，且这 5 个都 <30ms（`experiment-switches.md:18` 原文「daily 的命中用例都 <30ms」）；
- 未命中的 c1/b4/a2 属于「根来源非新分配」，**0.844 已实测放宽后 daily ±0% 并回退**；
- 剩下的用例里，循环要么元素是非堆（`d2_stats` 的 `for x in xs` 是 `list[float]`，本就没有 RC churn），要么容器来自运行时新表达式（`a3_text_transform` 的 `for ch in word.lower()`、`for w in args[1:]`，`a2` 的 `for raw_line in text.splitlines()`）——上一行那一类；而真正吃掉时间的是循环体里的字符串/字典逐次读写。

所以对 Q1 的答案是：**还差 4 条规则，能覆盖 6 个用例，但期望收益是 0%**；borrow 这条线应当结账，而不是继续加规则。

**Q2：把 RC 记账变成「函数内零记账」要改什么 ABI？deferred RC 与 temp stack 的关系？成本与风险？**

- 真正能到「函数内零记账」的只有 **Perceus 式 owned/borrowed + move**（§3.3）：改的是**函数签名的 ownership 位**（模块接口表 + modcache 键），不是调用约定本身；
- **deferred RC 走不通**（§3.7），它与现有 temp stack 不是「同一个东西的两个版本」：temp stack 延迟的是**表达式临时值的释放**（语义上不可观测，因为临时值没有名字），deferred RC 延迟的是**对象的归零**（可观测：`__del__`、GC 判根、RSS）。前者已经做到「净零即删除」（`stmt.cpp:296-299`），后者会毁掉 C2/C3；
- 成本：§3.3 4–6 人日；风险：接口位不进缓存键 = 静默错值（本仓库历史上最贵的一类 bug）。

**Q3：哪些类型/对象能静态证明无环，从而彻底不进 GC 链？现在只做到字符串/无堆字段实例？收益多大、代价是什么？**

现状比「只做到字符串」略多：`str`/`float 盒`/`range`/`struct`/无堆字段实例（`rt_core.c:1356-1367`）+ `dict[str,标量]`（LEAF）+ 标量元组（UNTRACKED）。
可扩展到的闭包：`list[T]`/`tuple[...]`/`dict[K,V]`/`set[K]`/`deque[T]`/`list[list[str]]` 这类**元素类型无环**的容器；**不能**包含 `unknown`/`Any`/`object`、递归类（`Node.next: Node`）、有动态属性的类、生成器/闭包。
收益：每个容器一次 link+unlink（实测同级机制 7.9% profile）；代价：类型格 + 写入点保底，3–5 人日，失败模式是泄漏。

**Q4：确定性析构现在满足到什么程度？和 CPython 的 `__del__` 时序差异会不会成为语义债？**

| 路径 | 现状 | 证据 |
|---|---|---|
| RC 归零 | 立即释放，`__del__` 在 `rc_unlink` 之前调一次；析构中再触发析构则跳过（防重入）；`__del__` 抛异常 = abort | `rt_core.c:1343-1347`、`rt_del.c:50-68`、`docs/runtime.md:1009-1011` |
| 异常展开 | setjmp 路径 `pa_frame_unwind` 逐帧释放 owned 槽；零开销 EH 路径 `pa_frame_unwind_to_cfa`（方案 G）语义等价 | `rt_exc.c:20-38,204-214`、`docs/exc-frame-cleanup.md:§5` |
| 早退 | `fixup_early_releases()` 补发「出口发射时还没 owned」的槽释放 | `impl_slots.cpp:303-317`、`docs/strfix-rc-early-return.md` |
| 容器清空 | `list_destroy`/`dict_destroy` 立即逐元素 dec | `rt_list.c:150-172` |
| 模块退出 | `release_globals()` → `GcShutdown` → `RcShutdown`，顺序 = 全局下标序 | `impl_slots.cpp:325-332` |
| 环 | **`__del__` 永不执行**（清扫不跑用户代码） | `docs/runtime.md:1011`、`rt_core.c:2768` 在 `pa_rc_dec_slow` 内 |

**语义债判断**：会。三处与 CPython 可观测不同：① 环内 `__del__` 不执行（CPython 会执行）；② `__del__` 抛异常 abort（CPython 打印后继续）；③ 模块退出顺序与 CPython 的 `atexit`/模块清理不同。
建议：**不追平，改为把契约写死**（§3.12），否则任何「让 GC 更懒/更晚」的优化都会被这条债挡住。

**Q5：如果只能做一件事，选哪一件？**

**选 §3.1（静态无环 → 链外）**。排序理由：
1. 它是唯一「按分配计费」的杠杆——RC/GC 的其它成本都已经按「次」被优化过（内联、池、批量 dec、借用），只剩 link/unlink 是每次容器分配都付；
2. 机制已存在且被判负清单里**没有**这一条（untracked 元组、leaf dict 都是正收益先例）；
3. 失败方向是泄漏而非 UAF，且 LSan + RSS 红线能兜住（C6）；
4. 验收不依赖 perf（`rc_link` 计数 / `gcstats set=` / LSan / RSS），符合 C7。

### 3.10 依赖 C 组：确定性度量设施

本次分析里最缺的事实是「**每个基准到底 GC 跑了几次、链上多少对象、RC 慢路径多少次**」的**当前版本**数字（现有数字散落在 0.7xx/0.84x 的文档里，版本不可比）。
建议 C 组把 `PYADAMAS_RC_STATS`/`PYADAMAS_GC_STATS` 的输出做成一次基线快照（12 基准 + 44 daily），作为 §3.1/§3.2 的验收底稿——这不是性能测量，是**确定性计数**，不受本机 perf 限制。

### 3.11 P2 闭包环境扁平化（小项）

`write_cell`（`impl_slots.cpp:338-350`）走 `env` list + `field_load`；对「捕获集固定、env 不逃逸」的闭包可以把 env 改成定长元组并免掉元素级 inc（元组 kind 0 已 untracked）。收益小（daily 里闭包不多），列此备查。

### 3.12 P0 确定性析构契约「测试化」（低成本止血）

不加机制，只加钉子：① 析构顺序（同一作用域多个对象）；② 异常展开时中间帧的析构顺序；③ `__del__` 里再触发析构（跳过）；④ 环内 `__del__` 不执行（**把差异写成 expect**）；⑤ 容器 `clear()` 立即释放；⑥ 模块退出顺序。
成本 0.5 人日。价值：后面任何 GC/RC 改动都有回归网，且把「语义债」变成「已文档化的契约」。

---

## 4. 推荐实验序列

### 4.0 「机制建设」与「收益兑现」分开

- **机制建设**：类型格、分配点参数、写入点保底、程序级判定器、counter。产出是「能开/能关、flag-off 逐字节不变」；
- **收益兑现**：拿 daily + 12 基准 A/B，决定默认档位（`-O3` 先开，再谈 `-O2`）。

**纪律**：每一步都必须能回答「flag-off 是否 asm 逐字节不变」（本仓库对所有新门控的硬要求，`experiment-switches.md:18` 的口径）。

### 4.1 P0（1–2 周，串行）

| 步 | 内容 | 类型 | 最小可信实验（≤1 人日） | 验收指标 | 回退条件 |
|---|---|---|---|---|---|
| P0-1 | 加 `rc_link`/`rc_unlink` 计数 + `gcstats` 一次性基线（12 基准 + 44 daily） | 机制 | 单例跑 `PYADAMAS_RC_STATS=1`，看计数非零且稳定 | 计数可复现（同二进制两次相同） | — |
| P0-2 | `ty_is_acyclic()` 类型格 + `PYADAMAS_ACYCLIC_STATS=1` 打印「哪些类型被判无环」 | 机制 | 对 12 基准 + daily 打印判定表，人工核对 | 误判 0（尤其 `binary_trees` 的 Node 必须判**有环**） | 任何误判 → 修格，不带病前进 |
| P0-3 | `list`/`dict`/`tuple` 分配点接受 `acyclic` 位，走 `rc_alloc_leaf` | 机制 | `list[int]` 合成例：`rc_link` 计数应降为 0 | 命中率 ≥90% 的 `list[int]` 分配 | flag-off asm 不变必须成立 |
| P0-4 | 写入点保底：非无环值写入 → `pa_rc_track` | 正确性 | 构造 `l: list[int]` 经 unknown 通道塞入 list 的用例（应升级为 tracked） | 该用例 LSan 0 泄漏、GC 能收到环 | 任何 UAF/错值 → 立刻回退 P0-3 |
| P0-5 | 收益兑现：flag-on/off A/B | 兑现 | 12 基准 + 44 daily，taskset + min-of-9 | 见 §4.4；**daily 聚合 ≥ +1% 才默认化**，否则只留 `-O3` | daily 聚合 ≤0 → 只保留 opt-in |

**解锁关系**：P0-2 解锁 P0'（§3.2 的整程序判定）；P0-3/4 解锁 §5 里「容器链外」的全部后续（含 DPS 复用）。

### 4.2 P1（P0-5 之后，2–3 周）

| 步 | 内容 | 类型 | 最小可信实验 | 验收 | 回退 |
|---|---|---|---|---|---|
| P1-1 | §3.4 last-use 转移（不改 ABI） | 机制+兑现 | 一个「循环里 `f(local_list)`」的合成例，看 `inc` 计数下降 | ASan 全绿；`13_gc/174/92_exc_inline_rc` 不变 | 任何 UAF → 回退 |
| P1-2 | §3.3 接口 ownership 位（模块内先行） | 机制 | 单模块两函数，看 `inc` 减少 | modcache 键含新位（改签名后必须失效） | 跨模块场景不改，只做模块内 |
| P1-3 | 跨模块铺开 | 兑现 | 跨模块 fixture + `tests/modules` 全量 | 输出逐字节一致；difftest 0 不一致 | 任一模块用例红 → 回退 P1-3 |

### 4.3 P2（按需，不排期）

- `rc==1` 原地 append/extend（§3.6）：先做「daily 里该形状出现次数」的统计，**0 命中就不做**；
- 闭包 env 扁平化（§3.11）；
- 字符串 builder/rope：先量化 daily 里 `+=` 链的长度分布，再决定（STR_IADD 的教训是「合成热、daily 冷」）。

### 4.4 无 perf 的判定路径（本机强制口径）

任何「变快了」的结论必须由下列**至少两类**支持，否则视为未验证：

| 判据 | 怎么做 | 为什么可信 |
|---|---|---|
| **确定性计数** | `PYADAMAS_RC_STATS=1` 的 inc/dec/temp/cleanup/link 计数；`PYADAMAS_GC_STATS=1` 的 `#N minor set= freed=` 行 | 与机器负载无关，两次跑必须逐字相同 |
| **callgrind Ir** | `valgrind --tool=callgrind --callgrind-out-file=...`，固定输入，取 `Ir` 总量 | 确定性指令数，替代不可用的 `perf instructions:u` |
| **asm 差分** | flag-off 与基线 `cmp` 生成 `.s` | 证明「没命中」时零影响（本仓库所有门控的硬纪律） |
| **墙钟** | `taskset -c <核>` + 打乱顺序 + 奇偶轮 ABBA + BURST + min-of-N（N≥9，长案 N≥15） | 对付 2–3× 噪声；只看中位数/p25 同向 |
| **RSS** | `/usr/bin/time -f '%M'` | 2.2MB 红线（C6） |
| **LSan** | `PYADAMAS_TEST_ASAN=1` + `detect_leaks=1` 全量 | 环泄漏的唯一可靠探测器 |

**通过阈值（建议）**：`obj_dispatch` 保持 ≥ −40%（borrow 的既有成果不许回退）；12 基准合计不退化 >1%；daily 44 案聚合 ≥ +1% 且 p25 同向。

---

## 5. 明确不做（含「看着很香但不成立」）

| 方向 | 为什么不做 | 出处 |
|---|---|---|
| 弃 RC 换 tracing GC | 0.843 量化：RC 不是普遍性大头；且毁 `__del__` 与确定性析构 | `rc-cost-analysis.md:45-53` |
| deferred / coalescing RC（Bacon–Rajan、RCimmix、Ulterior） | 头无 spare 字；minor GC 用 `rc>0` 判根会被破坏；`__del__` 时机后移 | §3.7、`runtime.md:1044` |
| GC 阶段 2 / 后台标记线程 / 增量标记默认开 | 已判负：−24%、−32%~−52% | `concurrent-cycle-gc-design.md:§8-9` |
| 48B RC 头 | 两处硬冲突（`marked` 存 young 下标、只降 6.7% RSS） | `mem-rc-header.md:33-50` |
| 批量 dec + 永生检查 | 已在明确不做清单 | `next-round-plan.md:377` |
| borrow 判据再放宽（根来源 / append-only / dict 根） | 0.844 实测 daily ±0% 并回退；queue_sim 形态伴随重赋值，细化后仍不命中 | `borrow-loop-design.md:186-200` |
| 逃逸分析 / 栈分配 / scalar replacement / 堆槽提升 | 堆槽提升实测 +5.5%（池饱和）；且本仓库无 SSA | `heap-slot-promotion.md:59-92` |
| SSA / 槽位 SSA / 图着色 / 块级分裂 | 明确不做 | `next-round-plan.md:377` |
| 弱引用 / 断环 API | 语言面新增，且与「确定性析构」的组合语义要从头定义 | — |
| 环内 `__del__`（清扫期跑用户代码） | 清扫器刻意不跑用户代码（`runtime.md:1011`），改了要重做整个 GC 的可重入性；收益是「对齐 CPython」，不是性能 | — |
| arena / region / 借用检查（Rust NLL 式） | 与 Python 的动态语义冲突，属于换语言 | — |
| NaN-box int-tag / TYPE_TAGS 强制开 | 已判负（+37%~+77%、matmul +660%） | `experiment-switches.md:23-24` |

---

## 6. 开放问题（需 lead 拍板，≤5 条）

1. **`__del__` 的语义债是「写死契约」还是「追平 CPython」？** 我建议写死（环内不执行、抛异常 abort），否则 §3.1/§3.2 的「让 GC 更懒」会一直被这条债挡住。若要求追平，成本 ≥1 人月且要重做清扫器可重入性。
2. **`-O3` 的 borrow 是否下放到 `-O2` 默认？** 现有证据支持「保持 `-O3`」（daily ±0.1%、d6 有 +1~2% 的疑似布局回归）。这是一次结账，不是研究项：要么默认，要么写进「保持 opt-in」。
3. **P1 的 ownership 位是否允许动跨模块接口表？** 只做模块内（安全、收益小）vs 全链路（收益大、modcache/ABI 风险）。我建议先只做模块内，把跨模块留到 P0 收益兑现之后再评估。
4. **验收阈值是否接受「确定性计数 + callgrind Ir」替代 `instructions:u`？** 本机 perf 不可用（C7），如果不接受，等于所有性能方案都无法验收。
5. **P0 的失败模式（泄漏而非 UAF）是否可接受？** 我按「LEAF + LSan + RSS 红线」设计；若 lead 要求「零泄漏证明」而不是「检测」，则需要形式化的类型格证明，成本 ×3。

---

## 附：本文引用的关键位置速查

| 主题 | 位置 |
|---|---|
| 所有权约定 | `src/lower/impl_rc.h:6-12` |
| 只读形参借用 | `src/lower/impl_slots.cpp:379-480` |
| 出口释放 / 早退修补 | `src/lower/impl_slots.cpp:148-186`、`:303-317` |
| 返回值所有权 | `src/lower/impl_slots.cpp:250-336` |
| borrow 判定 | `src/lower/borrow.cpp:699-868` |
| RC 头 | `runtime/rt_internal.h:497-544` |
| 链外判定 | `runtime/rt_core.c:1356-1367`、`:2466-2532` |
| 链维护 | `runtime/rt_core.c:2233-2307` |
| 临时栈 | `runtime/rt_core.c:2835-2886` |
| 程序级索引判定 | `src/ir/ir.cpp:460-500` |
| 内联 RC 快路径 | `src/backend/call_rc.cpp:77-170` |
| GC 设计 | `docs/runtime.md:1029-1099` |
| 判负结账 | `docs/experiment-switches.md`、`docs/next-round-plan.md:360-378` |
