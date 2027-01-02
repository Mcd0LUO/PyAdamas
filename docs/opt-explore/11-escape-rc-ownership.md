# 11 · 逃逸、对象消除、RC 与所有权/借用

## 汇总卡片

- **Top1 根因**：escape 只处理无循环、无动态下标/追加/调用/EH/闭包的标量容器和单构造对象；C3 动态 list 中的自定义对象、B1/H2 变长 bytes 不在能力集。
- **Top2 根因**：`lower/borrow.py` 主要接受稳定**参数根**的只读元素；C3“先 append、后遍历”的局部 list 根和循环迭代器未必免 RC。即使循环 RC 被消，1200 万次分配、扩容、退出释放仍在。
- **Top3 根因**：bytes/str/dict 缺少“构造—消费—查询/插入”融合；H2 查询可走区间键，但新 key 插入仍须复制。
- **现代模式**：Graal PEA+SROA/allocation sinking；Perceus/Koka FBIP 复用计数；Swift/Koka 借用推断；COW/区间键、NRVO 与区域/arena。
- **最大估算收益**：C3 `2095.2ms → 约800–1050ms`，**L**；C++ 738.4ms 仅为外部参照。B1 若完成 bytes 直读融合，粗估 `591.5→350–500ms`（M，低置信）。G13/D9 不建议按临时装箱收益立项。
- 说明：按磁盘含未提交改动的源码静态阅读；未编译、未跑基准。数值来自 `BRIEF.md`/`build/ultra-result.md`。

## 1. 现状

### 1.1 escape 与 escape_local

`src/opt/escape.py` 是严格的**函数内标量聚合消除**，不是通用逃逸分析。总闸拒绝闭包、handler、EH、未知调用、非返回调用、循环等（`escape.py:28-55`）。标量仅 `int/bool/float`（`:9-15`）；list/tuple 要求唯一 def、只读、常量下标/`len`、无 `rw_slot`、无 RC 残留（`:64-104`）。自定义类还要求字段全标量、单构造块、字段只由构造写一次且后续仅常量读取（`:121-248`）。

`src/opt/escape_local.py` 做跨基本块字段传播：`_escape_local_checks` 明确 `loop_count==0`（`:539-554`），拒绝参数、别名、全局、动态下标、调用和非唯一 temp/take（`:557-698`）；命中后把 `field.get` 替换为初始化值并删除对象、字段指令和临时 RC（`:405-538`）。`escape_function` 也只在无循环时调用它（`escape.py:590-607`）。

`src/ir/scalar.py` 的 `scalar_replace` 是把标量 slot 提升为 SSA/phi，不是聚合 SROA；它同样拒绝闭包/EH 并保护容器流式访问（`:36-56,:100-127`）。

可消除类型：

| 对象 | 当前边界 |
|---|---|
| 标量 list/tuple 字面量 | 无写、无动态索引/追加、无调用/别名/异常；可消分配及对应 temp RC |
| 标量字段类实例 | 单构造、单字段写、常量字段读、无容器/参数/返回/循环/EH/闭包 |
| tuple 投影 RC | `src/opt/rc.py:432-545` 只消连续标量投影的 inc/dec，不取消 tuple 分配 |
| 动态 list、`[0]*n` 后写、bytes/str/slice、迭代器、闭包、生成器 | 当前基本保留；循环/动态容量/未知调用/异常均会 bail 或跳过 |

闭包捕获变量由 list cell 承载（`src/lower/closure.py:1-4,306-329`），生成器另有堆帧和 EH 状态（`generator_frames.py:786-821`），因此不能按普通标量对象处理。

### 1.2 RC、所有权与借用

`docs/design/gc.md:15-25` 规定：32 字节 RC 头、immortal 位、temp 栈、`pa_rc_temp_take` 转移、slot/字段/容器/返回持有引用；`rc=0` 立即 dtor 并级联释放，`__del__` 调用一次且有重入保护。当前是 **RC + cycle collector/分代 GC**，不是 PyPy 的纯 tracing GC；PyPy 文档也说明其 GC 为 tracing 模型（<https://doc.pypy.org/en/latest/gc.html>）。

`src/ir/ownership.py` 提供 `UNKNOWN/BORROWED/OWNED/IMMORTAL` 和 read/write/capture/consume 效果（`:3-13`），并从定义、引用边、调用和返回推导所有权（`:64-193`）。文件明确：RC 事实不能证明所有别名失效（`:1-2`）。

`src/lower/ownership.py` 把事实用于退出动作：借用/refined slot 不释放，未写参数走 param hole，acquired/堆对象按情况 dec（`:18-40,:63-69`）。`src/lower/borrow.py` 是保守的只读容器借用优化，不是完整 Rust 式借用检查：只接受**参数根**、稳定容器、无变异/逃逸/未知调用/异常的形状（`:188-240,:483-490,:663-752`），入口为 `borrow_readonly_slots_fn`（`:753`）。`tests/run/borrow_readonly_loops.py:1-8,107-120` 同时规定命中和变异/别名/逃逸必须跳过。

`src/ir/rc_verify.py` 校验 temp、take、参数/返回和普通退出平衡，但注释说明隐式异常路径不在完整覆盖内（`:9-11,:276-343`）。

### 1.3 为何仅 O3 默认开

`src/opt/pipe.py:96-112` 在 O3 第一次 inline 后插入 escape；O2 只有 scalar/RC/immortal 等。`docs/design/roadmap.md:42` 明确“only O3 runs escape by default after inline”，`:105` 要求 SCCP/GVN/DSE/escape 组合逐项消融后才能扩大默认开启范围。源码没有记录“O2 开 escape 已造成某一具体语义错误”；保守原因是 inline 前候选少，且循环、别名、异常、闭包和动态容器的前提尚未证明可泛化。

## 2. 热点核对

### C3：分配/释放最可能是主成本，但需计数证实

`main.py:610-633`：`ANode` 只有三个 int 字段；循环 1200 万次构造并 `nodes.append`，之后遍历读取 `p.a/p.b/p.c`。它违反无循环、动态 append、容器持有和循环回边等条件。

可静态确定的是：**1200 万次对象分配与最终释放**，以及 list 扩容/搬迁（精确 memcpy/realloc 次数取决于 runtime 实现）。不能仅凭源码断言每次字段遍历都有 inc/dec：若 `for` 或借用路径命中，循环元素 RC 可能已消除；但现有 borrow 明确从参数根开始，而 `nodes` 是函数内填充后再遍历的局部 list。建议用 `PYADAMAS_RC_STATS=1`、`PYADAMAS_GC_STATS=1` 和 `asm` 区分分配、list 增长、遍历 RC、退出 dec。

C3 没有 `__del__` 和嵌套堆字段，是叶对象/值元素布局或批量 arena 的候选；但推广到一般类时，析构顺序、嵌套引用、循环、弱引用、GC 写屏障、身份比较和跨线程转移都必须保留。

### B1：真有 bytes 分配复制；字符迭代不装箱

`main.py:256-280` 每轮写 60 个数字字节，再 `bytes(digs)`、`len`、`for c in s`。`digs` 在计时外分配一次；`bytes(digs)` 调用 `pa_bytes_from_list`，由 `rt.str_alloc_raw` 分配并复制（`runtime/selfhost/range_sb_mod.py:140-157`）。bytes 下标返回 `IR_INT`（`src/lower/expr_gen.py:248-250`），迭代元素也是 int（`src/lower/builtin2.py:195-199`），因此“每个字符生成临时 Python 装箱对象”不成立；真实成本是 bytes 分配、复制、边界检查和算术。

若构造后到消费前 `digs` 无写/append/未知调用/别名失效，可把 bytes 构造和只读迭代融合为直接读 list 槽或固定字节缓冲；越界值仍须在原构造点抛出相同异常。

### G13：不是临时装箱，也不是典型 escape 收益

`main.py:1419-1507` 的 `grid[up+l]` 等访问由 `expr_gen.py:244-250` 降为 `pa_buffer_get_i32/f64`，返回机器整数/浮点。`src/backend/o2_idx.py:439-495` 可见 list 标量索引的长度检查、data 指针和 8 字节加载；buffer 是否保留额外 kind/边界调用需看汇编或 `rt_api_memory.h:51-56`。

G13 的 7901.5ms 更像通用索引、边界/类型检查、地址计算、缓存布局和循环结构问题。本分区不应承诺靠消除 RC/装箱降到 C++ 387.0ms；应交给索引、数值和向量化工作。

### D9：热循环没有每消息 closure/tuple

`main.py:832-867` 的 worker 收发整数并写 `out[k]`；`go d9_worker(...)` 是固定已知函数和参数（`src/lower/vthread.py:247-269`），任务帧只随固定 worker 数创建。D9 的 2440.6ms 更可能在 channel、调度、唤醒、锁或 vthread 复制，不是每消息闭包/tuple 分配。

### E/F：边界缓冲与文件 API

E4 每请求构造 `str(k).encode()`、拼接 bytes，`str` 非单位数会分配（`str_numconv_mod.py:172-203`），但请求进入 `net.send_all` 并可能被发送层合并（`runtime/rt_net.c:446-451`）；当前 441.5ms 已接近 C++ 439.8ms，优先级低。F1 的 1MiB chunk 复用（`main.py:1177-1198`），205.2ms 接近 C++；F2 每次 `os.read` 返回 bytes 是 API 语义（`:1201-1222`），复用需要 `read_into`/可写 buffer 协议，不是 escape 分析。

### H2：已有 key 可零拷贝，新 key 必须物化

`main.py:1596-1658` 每 token 切片、成员判断、再字典访问。`pa_bytes_slice` 分配复制（`bytes_mod.py:457-475`）。已存在 key 可使用 `(base,offset,len,hash)` 区间查询；首次插入的新 key 必须复制，因为 dict 长期持有它，而保留整个大输入 buffer 会把 token 内存放大为整个 corpus。成员检查和取值还可合并为 find/insert。无插入率、哈希耗时和切片占比前，只能给低置信假设：1930.1ms 可能降 20%–40%，约 **1160–1540ms**，不能承诺 C++ 107.1ms。

## 3. 可借鉴模式

1. **Graal PEA/SROA/allocation sinking**：虚拟对象延迟到分支、调用、异常、返回等逃逸点物化；分配可下沉到短生命路径或栈/区域。当前 pass 是单块、无循环、无动态容器，需增加 CFG 生命周期、phi、容器元素状态和分支物化。<https://www.graalvm.org/research/publications/2014/escape-analysis-in-graal/>
2. **Perceus/Koka FBIP**：用 drop/reuse 计数和构造函数复用合并释放与分配；仅对唯一引用、无 finalizer、无循环/外部别名的对象安全。<https://dl.acm.org/doi/10.1145/3453483.3454032>；<https://koka-lang.github.io/koka/doc/book.html>
3. **Swift/Koka 借用推断**：只读参数在调用期由调用方保活，消除 guaranteed 路径的 retain/release；跨过程 call-effects 和容器失效分析可把局部稳定根、迭代器和返回值纳入。Swift 参考：<https://docs.swift.org/swift-book/documentation/the-swift-programming-language/automaticreferencecounting/>。
4. **唯一性/COW、NRVO、析构合并**：唯一可变容器可原地更新，多引用才 copy-on-write；内联后的返回对象可继续标量化或直接构造。C++ 复制消除：<https://en.cppreference.com/w/cpp/language/copy_elision>。Python 的 `is`、异常、动态属性和跨模块别名使 NRVO 不能无条件照搬。
5. **区域内存**：ML 系区域适合无环、无 finalizer、短生命的 parser 临时值和批量叶数组；但必须兼容异常、生成器、vthread 挂起、GC 根扫描和 channel 所有权。

## 4. 落地方案

### P0：归因 + B1 融合 + 局部只读借用

- 用几十行微基准和 `PYADAMAS_RC_STATS` 比较 O2/O3/`--opt=escape`；记录分配字节、inc/dec、GC、list 容量、汇编中的 `pa_rc_*`/`pa_list_*`。禁止跑整套 ultra-bench。
- B1：新增或扩展字节构造—消费融合。前置：元素为合法 int、构造后无写/append/未知调用/别名使 list 失效、迭代器不逃逸；非法值仍在原构造点抛异常。失败时保留原 `bytes` 复制路径。
- 借用：把 `borrow.py:483` 的参数根扩展到“填充结束后循环只读、无变异、无未知调用、无迭代器逃逸”的局部根；保留 append/set/del/方法/闭包/EH/生成器/vthread 拒绝逻辑。它能减遍历 RC，但不能替代 C3 分配/释放优化。

### P1：C3 容器值化/叶区域；H2 区间字典

- C3 有两条可回退路线：
  1. 为全标量、无 finalizer/嵌套边的 monomorphic `list[ANode]` 生成紧凑 SoA/值元素布局与 append/field 快速路径；
  2. 对可证明唯一的叶对象使用 arena/批量释放，避免逐对象 dec 和分配器开销。
- 必须保持：写前类型/范围检查及失败不改容器（`docs/reference/container-boundary.md:52-82`）；容器元素强引用、append 取得、清空/释放顺序（`docs/design/gc.md:15-25`）；`__del__` 一次、重入、异常和循环 GC 语义。有 finalizer、嵌套 heap、弱引用、`is`、跨线程或动态 `Any` 别名时回退普通布局。
- H2：增加 bytes range hash/equal 与 `get-or-insert` 内核；查询不复制，插入仍复制。区间视图必须保证 base buffer 存活、不可变且无写入；测试不同 slice、源 buffer 释放、hash 碰撞和字典顺序。
- C3 若统计证明分配/释放是主成本，目标约 **2095.2→800–1050ms**（估算，L）；C++ 738.4ms 不是保证值。若瓶颈转为索引/算术，应下调收益并移交数值/后端。

### P2：FBIP、区域、NRVO 与 COW

- 构造复用只允许精确 RC=1、无 finalizer/GC 写屏障/循环参与且释放与分配顺序稳定的 allocation site；C3 构建与遍历分离，单独 free-list 复用收益可能有限。
- 对短生命 bytes/str/tuple 做循环/函数区域或栈分配，统一异常 cleanup；对 inline 后返回的标量聚合做 NRVO/字段传播。
- 唯一性分析成熟后再做 list/dict/bytes COW；跨模块和未知容器不能仅因静态类型而跳过写屏障、RC 或边界检查。

## 5. 验证红线

- 语义：O0/O2/O3 与 Python 输出一致；重点跑 `borrow_readonly_loops.py`、`borrow_exception_paths.py`、`borrow_gc_pressure.py`、`for_iter_source_hold.py`、`rc_inline_fastpath.py`、`container_boundary_equiv.py`、`closure_binding.py`、`closure_cycle_gc_skips_finalizer.py`。
- 新增：C3 非法/嵌套/finalizer/异常/生成器/vthread/channel 测试；B1 非法字节和构造后变异；H2 新 key、重复 key、源 buffer 释放和不同 offset/length。
- 性能：报告真实命令、样本数、warmup、min/median、RC/alloc 计数；关键项噪声内或收益低于约 3% 时不默认开启。G13/D9/E/F 的校验和不得改变。
- 本轮未执行编译或基准，未给出实测新收益；所有区间均为待 P0 统计验证的假设。
