# 运行时

> **本文状态（2026-12-19）**：§对象布局、§异常、§循环收集、§内存模型已按 0.695–0.725 的源码重写；此后新增的运行时入口以 `runtime/rt_*.c` 与 CHANGELOG 为准。
> §函数表仍是 **0.287 口径的常用函数汇总**，不是完整清单；编译器按名生成 `call.rt pa_xxx`（见 `src/lower/ir.py` 的 `e_call_rt`/`e_call_rt_void` 与 `src/backend/emit.py`）。
> 旧 setjmp 异常口径与 0.271–0.300 补记已归档：[archive/runtime-setjmp-era.md](archive/runtime-setjmp-era.md)、[archive/runtime-0.271-0.300-addendum.md](archive/runtime-0.271-0.300-addendum.md)。

运行时按职责拆成 `runtime/rt_*.c`（引用计数与 GC `rt_core.c`；异常对象/handler 栈 `rt_exc.c`、零开销异常胶水 `rt_eh.c`、personality `rt_personality.c`；生成器 `rt_gen.c`、协程/事件循环 `rt_async.c` / `rt_task.c` / `rt_fd.c`、异步生成器 `rt_agen.c`、vthread `rt_vthread.c`；字符串/列表/字典/切片/大整数/缓冲/复数 `rt_str.c` / `rt_list.c` / `rt_dict.c` / `rt_slice.c` / `rt_big.c` / `rt_buffer.c` / `rt_complex.c`；类与 unknown 分派 `rt_class.c` / `rt_any.c` / `rt_del.c`；文件/time/random/os/subprocess；itertools/collections/json/re/format/functools/deque/datetime；C FFI `rt_cffi.c`；P4 语言缺口 `rt_lang.c`；哈希/Base64 `rt_hash.c`；调试/traceback `rt_debug.c` / `rt_diag.c`；模板 `rt_templ.c`），共享接口在 `runtime/rt_internal.h`；各部分编成可重定位对象后用 `ld -r` 合成 `rt.o`，由 `pyadamas build` 链接进每个生成的程序，只依赖 libc 和 libm。**PyAdamas 编译器本身不链接它**（`PYADAMAS_RT_OBJ` 只是把路径编进二进制，供 `cc` 使用）。

## 早期变更（R54–R62，审计参考）

> 完整审计地图/不变量/已知债见 `docs/arch/149-runtime-audit-brief.md`；本文其余章节为 R52 前后的完整手册。

- **R54 深链析构**：嵌套容器 drop 爆 C 递归 → dtor 深度闸 128 + 显式回收栈迭代回灌（`rc_release_zeroed`，延迟点在 `rc_unlink` 前）；1e6 层/10 万层 vthread OK；**>128 层分叉析构顺序与 CPython trashcan 有同类偏差已登记**（`docs/arch/118-r54-rcdestroy.md`）。
- **R55 fresh-slice 复用**：`pa_list_slice_reuse_do`（默认开）单调用化 + `pa_list_slice_reuse`（R54 fresh-list 复用）；fannkuch Ir −16.4%、churn −53%。涉及 slice/list 别名语义，审计时确认无别名破坏。
- **R62 动态分配检查**：`pa_dyn_check(v, kind, cid)`（`rt_class.c:42`）从 R62 起真实发射（Any→有标注 `list[类]` 的运行期检查；修前静默错值）。
- **R62 运行时状态**：canonical 572/572（IR+asm 逐字节）、fixedpoint PASS、T5 全绿；本文对象布局/函数表章节末尾若与 R54/R55 描述冲突，以本节 + 149 简报为准。

## ABI 约定

运行时函数不是给用户调的，是给生成代码调的。约定只有三条：

1. 所有参数和返回值用 `int64_t` 或 `double` 传，指针就当 `int64_t` 用。没有按值传结构体。
2. 参数个数固定，不检查类型——类型在编译期已经确定，运行时不再打标签。
3. 出错不返回错误码：可恢复的运行时错误抛 Python 异常（`pa_raise_c` → `exc_longjmp`，`try` 能接住）；内部不变量错误 / OOM 走 `panic_c` 直接 `exit(1)`。

因为生成代码把每个值都放在 8 字节栈槽里，`int64_t` 和指针天然同构；浮点用 `double` 走 xmm 寄存器，由 SysV 调用约定保证。

## 对象布局

**隐藏的 RC 头是 32 字节**（0.695 落地，`_Static_assert(sizeof(PyAdamasRc) == 32)`）。0.695 之前的 64 字节头
（`next/prev/rc/dtor/release/size/kind/marked` 各 8 字节）已作废；当时的压缩测量与评估记录在
[mem-rc-header.md](archive/mem-rc-header.md)（注意那是「未实现」阶段的口径，结论已在 0.695 落地，数字不要当现状用）。
负载指针在头之后，`pa_rc_inc` / `pa_rc_dec` 从负载指针往前 32 字节找到头，`h->rc` 落在 `p - 16`。

```c
typedef struct PyAdamasRc {
    struct PyAdamasRc* next;   /* +0  堆链 */
    struct PyAdamasRc* prev;   /* +8 */
    uint32_t rc;               /* +16 引用计数；0x80000000 = 永生（0.695 起从 INT64_MIN 改成 u32 哨兵） */
    uint32_t size;             /* +20 分配字节数（>4GiB 显式 panic），GC 保守扫描范围 */
    uint8_t kind;              /* +24 精确类型（u8，见下） */
    uint8_t marked;            /* +25 6 个 GC 标志位 */
    uint16_t pad;              /* +26 */
    uint32_t young_idx;        /* +28 young 代数组下标（0.695 从 marked 高位拆出，防 u16 下标回绕的静默 UAF） */
} PyAdamasRc;
```

`dtor` / `release` **不在头里**（0.686–0.695：释放路径表化 + 头压缩）：通用 kind 查静态表
`pa_rc_ops[64]`（`runtime/rt_core.c`，下标 = kind，`NULL` = 没有），用户实例从类元数据取
（`payload[0] -> vt -> (vt-10)[8]/(vt-10)[9]`，见「用户对象」）。`rc_alloc(size, dtor, release, kind)`
的 `dtor` / `release` 形参只为兼容旧调用点保留，0.695 起运行时不再写进头。

### kind

`kind` 是 u8。`runtime/rt_internal.h` 当前枚举 **39 个值**：

- `0–12` 是 13 个 universal kind：`STR`=0、`LIST`=1（tuple 同 kind）、`OBJ`=2（旧 catch-all，只剩自检分支用）、
  `CLOSURE`=3、`DICT`=4（set 同 kind）、`INSTANCE`=5、`RANGE`=6、`STRUCT`=7、`CPYFLOAT`=8（CPython 桥的 float 盒）、
  `BIGINT`=9、`JSONNULL`=10、`JSONBOOL`=11、`BUFFER`=12；
- `13–38` 是 26 个 OBJ 子 kind（`OBJ_FIRST..OBJ_LAST` 连续区间，b2 每加一个 `OBJ_LAST` 就 +1；区间判定
  `pa_rc_kind_is_obj_payload`）：`OBJ_GEN`(13)、`OBJ_DATETIME`(14)、`OBJ_TIMEDELTA`(15)、`OBJ_PATH`(16)、
  `OBJ_DEQUE`(17)、`OBJ_FILE`(18)、`OBJ_AWAIT`(19)、`OBJ_TIMEOUT`(20)、`OBJ_CLASS`(21)、`OBJ_COMPLEX`(22)、
  `OBJ_EXCVALUE`(23)、`OBJ_TB`(24)、`OBJ_RANDOM`(25)、`OBJ_MATCH`(26)、`OBJ_REGEX`(27)、`OBJ_PROC`(28)、
  `OBJ_POPEN`(29)、`OBJ_EVENT`(30)、`OBJ_LOCK`(31)、`OBJ_QUEUE`(32)、`OBJ_TASKGROUP`(33)、`OBJ_TEMPLATE`(34)、
  `OBJ_INTERP`(35)、`OBJ_VT`(36)、`OBJ_CHAN`(37)、`OBJ_SEM`(38)。

> 口径注：CHANGELOG 0.695 摘要写的是「13 + 25 个精确 kind」，与当前枚举对不上（源码是 13 + 26 = 39 个值：
> b2 拆出 25 个 OBJ 子类型之外还有 b1 的 `OBJ_GEN`）。以 `runtime/rt_internal.h` 为准。

`marked` 的 6 个标志位（`runtime/rt_core.c` 宏）：`MARK`=1（本轮标记存活）、`UNTRACKED`=2
（不进堆链/索引/新生代，只由 RC 管理）、`YOUNG`=4（在新生代 `young_buf` 里，下标在 `young_idx`）、
`CONS`=8（诊断模式「只被保守根标活」计数用）、`LEAF`=16（索引叶子：留在 `rc_index` 但不参与 GC 记账，
默认 `gc_leaf_mode` 下 str/CPYFLOAT 用它）、`DEFER`=32（增量标记期已登记延后释放，防重复入 `gc_pend`）。

### 负载布局

`sizeof` 用 `cc -I runtime` 实测（2026-11-27 HEAD 8099cc5）：

| 类型 | 大小 | 布局 |
|---|---|---|
| `PyAdamasStr` | 40 B | `pub`@0（码点数；bytes 是字节数）、`len`@8（UTF-8 字节数）、`hash`@16（SSO 内联区；长串运行时挂非 ASCII 懒码点索引指针，字面量存编译期字典哈希）、`data`@24、`chash`@32（字典哈希缓存） |
| `PyAdamasList` | 48 B | `len`@0、`cap`@8、`data`@16、`elem_kind`@24、`heap_bits`@32（kind 2 的逐元素堆位图）、`bits_cap`@40 |
| `PyAdamasDict` | 112 B | `len`@0；热区前 64 字节 = `entries`/`index`/`order` 三个指针 + 8 个 int32（`cap`/`icap`/`nent`/`itomb`/`free_head`/`ord_len`/`head`/`tail`）；温区 = `key_kind`/`key_own`/`val_own`/`saw_heap` + `hash_slot`/`eq_slot`/`version`/`default_factory` |
| `PyAdamasDictEntry` | 32 B | `hash`/`key`/`val` 各 8B、`prev`/`next` 两个 int32（插入顺序链表） |
| `PyAdamasRange` | 32 B | `start`/`stop`/`step`/`len` 四个 int64，出边为零 |
| 用户对象 | 变长 | 负载 `+0` 是 vtable 指针，字段从 `+8` 起每 8 字节；有动态属性时字段后再加一个 8 字节槽存属性 dict（`dict_off`）；没有对应 C struct |
| 闭包 | 16 B + 8B/cell | `[code, n_caps, cell0..]` |
| 值类型 struct | 变长 | payload 就是 C 结构体本身，字段只有标量 |

分配统一走 `rc_alloc(size, dtor, release, kind)`（返回负载指针）。对象**不一定在 GC 链上**：
`rc_alloc_untracked` 的对象不进堆链/索引/新生代（全非堆元组；exact-RC 模式下连 str/range/struct 这类
叶子也走这条），只能由 RC 精确释放。`rc_alloc_leaf` 的对象保留索引成员资格但不参与 GC 记账（见「循环收集器」）。
`rc_dec` 归零时按 kind 表调 `dtor`，再按 kind/size 路由回对应 freelist（str/list/内联 list/dict/float 盒）或 `free`。

### 字符串

**对外长度 `pub` 放在偏移 0**，这是刻意的：`len(s)` 编译成一条 `movq (%rax), %rax`，
`if s:` 也只是读这个字段，对 str/bytes/容器通用——改成码点语义后这两条指令一行都
不用改，`len(unknown)` 也自动正确。`pub` 对 `str` 是码点数、对 `bytes` 是字节数；
`len`（偏移 8）恒为 UTF-8 字节数。不变量：str 满足 `0 <= pub <= len`（等号当且仅当
全 ASCII），bytes 满足 `pub == len`。

`hash` 只服务 SSO：≤7 字节的短串把字符内联在这 8 字节里（留 1 字节 NUL），
`data` 指向 `&hash`，长串 `data` 指向结构体后面的字符区。字典哈希缓存在
偏移 32 的 `chash`（FNV-1a + mix64，`0` = 未算）——SSO 短串和长串都能缓存。
`data` 在偏移 24（`pub/len/hash` 之后的第四个机器字）。

字符串有两种来源，负载布局完全一致，运行时函数不需要区分：

| 来源 | 分配方式 | 生命周期 |
|---|---|---|
| 字面量 | codegen 在 `.data.rel.ro` 里静态构造，前置 `rc = 0x80000000`（`PYADAMAS_RC_IMMORTAL`） | 与进程同寿，inc/dec 直接跳过 |
| 拼接 / 转换 | `rc_alloc(sizeof(PyAdamasStr) + len + 1, NULL, NULL, PYADAMAS_RC_STR)`，字符区紧跟结构体；≤7 字节只分配结构体本身，字符走 SSO | 引用计数归零时释放 |

堆分配的字符串尾部补 `\0`，方便调试时直接当 C 字符串看；但长度以 `len` 为准，内嵌 `\0` 是合法的。

<=128 字节的字符串走 freelist：按 8 字节分 16 档；小档（<=40 字节，覆盖
内联串和短堆串）每档最多缓存 512 块，其余档 64 块——`text.split()` 这类场景
全是内联短串，按 64 个的容量实测 64% 的放入直接溢出去 `free` 了。RC 归零时
不 `free`，而是回到同档池里，下一次同档分配直接复用。池块在进程退出时仍然
持有（静态根，不触发泄漏报告），总量由「16 档 × 每档上限」封顶（小档
512 块 × 5 档 + 其余档 64 块 × 11 档，百 KB 量级）。

<=7 字节的短串把字符内联在 `PyAdamasStr::hash` 的 8 字节里（留 1 字节 NUL），
`data` 指向这段内联区；长串仍用结构体后面的字符区。值仍然是裸指针，对象
本身仍走 RC（exact-RC 模式下串是 untracked leaf，不进 GC 链），所以这不是
tagged-value 级别的 SSO，只是省掉短串的尾部字符区。

串的哈希在第一次被字典使用时算好写进 `chash`（所有长度都能缓存，SSO
短串也一样）；**字面量的哈希在编译期算好**直接写进静态对象——`.data.rel.ro`
在 PIE + RELRO 下是只读的，运行时不能在上面做懒缓存。因此 `d["长键"]` 这类
重复查找不再每次重扫整串。

**SSO 串有专属分配/释放快路径**（R8，默认开，无独立开关——只在
「exact-RC（索引关闭）+ 单 M 堆 + 诊断全关」这一默认组合下启用，其余组合
自动回落通用 `rc_alloc_core`/`str_pool_put`，语义逐位相同）。`len<=7` 的对象
大小恒为 `sizeof(PyAdamasStr)`（40 字节、池第 4 档），通用分配器要付的
「kind 分派 + GC 阈值记账 + per-M 路由 + 诊断钩子」对它是常量；快路径把
模式位在入口序言（`pa_static_strs_init -> pa_str_fast_mode_init`）一次性判好，
热路径只剩池命中 → 写头 → 返回，释放则跳过归属统计/__del__/unlink/dtor 分派
直接挂回同档池。**wordfreq Ir −15.0%**（142.3M → 120.9M，callgrind Ir；
控制组用同一 harness 从 e042f4fb runtime 重编），其余基准 ±0.0~−0.5%：
queue_sim −0.39%、log_parse −0.49%、binary_trees −0.32%、dict_wordfreq
−0.15%、rec_memo −0.09%、nbody −0.01%（输出全部逐字节一致）。注意
`pa_heap()`/`rc_page_find()` 这类热小函数固定 `always_inline`——rt_core.c
变长会让 GCC 把它们踢出内联，queue_sim 曾因此 +1.9%（见代码注释）。

`PYADAMAS_STR_HASH_FUSE`（`runtime-env`，默认 **关**，`=1` 开）：拼接结果
`<=8` 字节时把字节拷贝与 `chash` 计算融合成一遍（FNV-1a + mix64，与
`dict_str_hash` 同一实现 `pa_str_hash_bytes`），等价于把「首次当字典键」的
懒算提前到构造点。对「拼完立刻当字典键」的负载是净赢（wordfreq 再 −1.4%），
对「只为拼长串」的负载是纯浪费（log_parse +0.8%），因此默认关。
默认关时 chash 留 0，走原来的懒算路径；两条路径共用同一
`pa_str_hash_bytes`，哈希值逐位一致。

单码点字符串（`s[i]`、`for c in s`、`chr()`）和 `"True"/"False"/"None"`
的转换结果是**静态永生对象**：`char_tab[256]` 一次性初始化好全部 256 个槽位
（索引开启时同时登记进 RC 索引），其中 0x00–0x7F 是合法单码点 UTF-8
（`pub = 1`），取 ASCII 字符
不再分配；0x80–0xFF 的单字节序列不是合法 UTF-8，这些槽位 `pub = 0`，只是给
`pa_char_str` 的低 8 位调用留一个确定对象，str 路径不会取到。非 ASCII 码点走
`pa_cp_str`，现编 1–4 字节（CPython 对 >U+00FF 也是新对象）。

**驻留表也导出给生成代码。** `PyAdamasStr* pa_char_tab[256]` 是上表 256 个载荷
指针，由 `pa_static_strs_init()` 填好；生成的 `main` 在序言里调它（顺序在
`pa_register_literals` 之后：驻留对象要不要登记进 RC 索引取决于是否走
exact-RC，必须等索引开关定下来再初始化）。于是单字节 ASCII 的 str 字面量直接
生成 `movq pa_char_tab+N(%rip), %rax`，和 `s[i]` 返回的是**同一个指针**——
`s[i] == "0"` 这类逐字符比较退化成一次 `cmpq`，连长度检查和字节比较都不用
做（生成代码里 `str ==` / `!=` 先比指针，不等才 `call pa_str_eq`；
`pa_str_eq` 自己第一行也是 `a == b`）。bytes 字面量不参与（`pub` 语义不同）。
`pa_char_str` 收的参数是**字符编码**不是数值：`str(7)` 要传 `'7'`（0x37），
传 7 会拿到 BEL 控制字符。

字符串不可变，共享对象与 CPython 的行为一致；`s[:]`、无变化的 `strip()`、
`''.join([x])` 也按 CPython 的做法直接返回原串（inc 一次）。

**小整数十进制串也做驻留**（`PYADAMAS_STR_INT_CACHE`，默认开、`=0` 回退）：
`str(i)` 对 `|i| < 1000` 首次用到时创建一个 immutable/immortal 对象（同
`char_tab`：`rc = IMMORTAL`、索引开启时登记进 RC 索引），之后调用零分配、
零 RC 记账；`chash` 在建表时用 `dict_hash_value(1, s)` 预算好（与懒算路径
同一份算法，值逐位一致），所以这类串当字典键时哈希也是零成本。表是惰性
填充的 `int_str_cache[1999]` 指针数组（0..999 与 -1..-999 两段），没用到的
值不占堆。回退开关 `PYADAMAS_STR_INT_CACHE=0` 时走原来的「每次新分配」路径。
注意返回值恒为永生的共享对象：`str(42) is str(42)` 变成 True（CPython 只对
单字符/短标识符保证同一对象，且 `is` 本来就是实现细节，等值/哈希语义不变）。

`static_str_init` 在初始化这些驻留对象时就把 `chash` 算好（含 `char_tab` 的
256 个单字节串与 `cp_str_cache` 的惰性项）；顺带修掉 `cp_str_cache` 里
`malloc` 出来的静态串 `chash` 未初始化的问题（BSS 的 `char_tab` 恒 0 掩盖了它）。

构造 API 收敛成：`str_new`（默认，扫描算码点数）、`str_new_bytes`（bytes，`pub=len`）、
`str_new_ascii`（已知全 ASCII）、`str_alloc_raw` + `str_seal`/`str_seal_n`（先分配后
填充，漏 seal 会留下 `pub == -1` 哨兵）。字面量的 `pub` 在**编译期**算好写进
`.data.rel.ro`——RELRO 只读，运行期不能懒缓存。

字符串迭代有**顺序游标**（`pa_str_char_at_cursor`）：降级器为 `for ch in s` /
`enumerate` / `zip` / 推导式 / 生成器各分配一对 int64 槽，命中「紧接着上一个码点」
时 O(1)。

非 ASCII 串另有**懒码点边界索引**（`PYADAMAS_STR_CP_INDEX`，`runtime-env`，
默认开、`=0` 回退旧策略）：`str_cp_to_byte` 首次随机下标/切片时在
`PyAdamasStr::hash` 上挂一个**渐进增长**的 int32 偏移表（`StrCpIndex` 头 + 条目），
只填到本次用到的码点、容量按 2 倍增长（首块 32 条，每条 4 字节，单串上限
1M 条 = 4 MiB）；表满、或 `len > 2GiB-8`（int32 放不下偏移）的串保留
「最近扫描点」hint 续扫。因此 `s[i]` 从旧实现的「每次从字节 0 重扫」的 O(i)
变成建表后 O(1)（建表本身摊还 O(1)/码点），长串顺序下标/切片不再 O(n²)。
R29 实测：581KB 的 CPython `pydoc_data/topics.py`（2488 个非 ASCII 字节，
579778 码点）顺序 `s[i]` 求和从 **~244s（131KB 前缀实测 12.4s，按 O(n²)
外推；全量实测 >148s 未跑完）** 降到 **0.02s**（RSS 5.4MB）；
`tests/run/str_cp_index.py` 用 N/2N 斜率卡住回归。

索引是纯缓存：字符串不可变；唯一的原地改写 `pa_str_iadd_slot` 在改内容前
`free` 表；RC/GC 的每条块释放路径（`str_pool_put` / `gc_free_body` /
`gc_free_body_fast_exit`）都调 `str_cp_index_free`。SSO 短串（`hash` 是字符区）
与只读字面量（IMMORTAL：`hash` 存编译期字典哈希、且不可写）不挂表，走原有
线性扫描。全 ASCII 串仍走「码点下标即字节偏移」的 O(1) 快路径，成本与改动前
一致。`=0` 回退旧策略：只给 `len <= 64KB` 的串建整表、上限 64K 码点。

### 列表

`cap` 是已分配容量，`len` 是有效元素数，`data` 是 8 字节槽数组。元素统一占 8 字节：整数直接放，浮点放位模式（`memcpy` 转换），指针放地址。**没有运行时类型标签**——取值时按什么类型解释由编译期决定。

`PyAdamasList` 结构体（48 字节，比早期多了 `heap_bits`/`bits_cap`）和 `data` 缓冲也走 freelist：
结构体最多缓存 64 个；`data` 按 64 字节分档，覆盖 <=8192 字节（128 档），小档（<=512 字节）
每档 64 块、大档每档 8 块（防囤内存）。复用时 `cap` 按档容量对齐（只会变大），销毁时先 dec
元素再回收缓冲。

**小列表合并分配**：小列表把 `data` 缓冲内联在「RC 头 + 结构体」同一个 malloc 块
尾部，建/销各只需一次池操作。两种块，按 `pa_list_new` 的**请求容量**选（同池块
的 `h->size` 必须恒定 —— `rc_alloc_core` 池命中不重写头字段）：

- 8 槽块（32+48+64=144 字节，`list_inline_pool`）：请求容量 0（空列表，常见于
  append 构建）或 5..8，以及定长构造快路径 `pa_list_new_filled` /
  `pa_tuple_new_filled`；
- 4 槽块（32+48+32=112 字节，`list_inline4_pool`）：请求容量 1..4 的列表字面量
  （`[i]`、`[a,b,c]`）。每块比 8 槽块省 32 字节（glibc chunk 160→128）。
  口径：4 槽块落地时（0.674，**还是 64 字节 RC 头**）gcbench RSS 47.8MB→41.4MB（−12.8%，
  CHANGELOG 0.674）；0.695 头压到 32 字节后 gcbench RSS 41.7MB→34.8MB（−16.6%）。
  两组数字的起点口径不同，不要相加。

两池上限都是 512 块。内联缓冲是块内指针，**不能 realloc / free**：append /
insert / 切片赋值增长越过内联容量时由 `list_buf_grow` 换 malloc + memcpy，内联区
从此闲置；销毁时按 `data == list_inline_at(l)` 判断是否还外部缓冲，头块按
`h->size`（48+64 或 48+32）整块挂回对应内联池，下次复用重新启用内联缓冲。
GC 清扫路径（`gc_free_body`）同样不能单独 free 块内的 `data` 指针。

`elem_kind` 是元素所有权类别，由降级器按容器静态类型算好：

| kind | 含义 | 写入时 | 覆盖 / 截断 / 销毁时 |
|---|---|---|---|
| 0 | 全部非堆类型 | 不 retain | 不 release |
| 1 | 全部堆类型 | 生成代码 retain | 运行时 release |
| 2 | unknown 或混合 | 堆→`rc_inc`，unknown→`rc_inc_unknown` | 覆盖/截断走注册表；销毁 / GC 清扫有位图时按位图判，否则 `pa_rc_dec_unknown`（整数是空操作） |
| 3 | 未定（只可能是空容器） | 第一次写入时定型并 retain | 沿用定型后的种类 |
| 4 | 全部 float（非堆 double 位模式） | 不 retain | 不 release（所有权口径同 0） |

kind 4 是 0.904 A1 新增：静态 `list[float]` 的元素是裸 double 位模式，跨 Any 返回边界后
动态 repr 只能靠容器头识别元素类型——`list_own_kind()` 把它当 0（无堆出边），
仅动态打印/repr 按 IEEE-754 double 格式化；与 int/堆/unknown 冲突时降级为 2。

`pa_list_new(cap, elem_kind)` 最小容量 4；请求容量 <=8 走合并分配（实际
容量 8），`append` 满了就翻倍。
`pa_list_set` / `pa_list_set_len` / `del` / 销毁都按 `elem_kind` 释放旧元素；
kind 2 的元素释放要么查全局 RC 索引（`pa_rc_dec_unknown`：先确认是堆指针
再 dec，所以整数和「看起来像指针」的字面量都不会被误减），要么走**逐元素
堆位图**。

位图 `heap_bits` 是方案 A：元素「是不是堆指针」在**写入那一刻**就知道（写入点
的静态类型），没必要事后到全局索引里反查。生成代码给每个元素多传一个
`heap` 标记（0 非堆 / 1 堆 / 2 unknown），`pa_list_append` 据此置位；一旦遇到
unknown（`heap == 2`）就把整个位图丢掉（`heap_bits = NULL`），退回索引反查的
旧路径——正确性优先。位图只给 kind 2 分配：kind 0/1 的销毁路径从不读它，
无条件分配等于给 `tuple[int, int]` 每次创建多一次 `realloc` + 清零。

目标容器原本是 kind 1、但接入了 unknown/混合元素时，运行期把 `elem_kind`
提升为 2。

kind 3 只出现在空容器上：`pa_list_prep(l, v, vk, owned)` 在第一次写入前
定型——`vk` 是值的静态种类（0/1/2），unknown 值查一次 RC 索引判断是不是
堆指针；静态种类和现有 kind 冲突时降级为 2。生成代码只在容器未定型、
种类冲突或值是 unknown 时调用它（`store_list_elem`），其余写入仍按静态
种类直接 retain。

**全非堆元组不进 GC 堆链。** 元组不可变，`elem_kind == 0` 表示元素全是非堆
值——对象没有任何出边，不可能处在引用环里，GC 完全不必看到它。codegen 对
元素个数 <=4 且全是整型机器字的 `tuple.new{a, b}` 走 `pa_tuple_new_filled`
（`n, elem_kind, a, b, c, d` 一次调用）：`elem_kind == 0` 时用
`rc_alloc_untracked` 分配——省掉 `rc_link` / `rc_unlink`、新生代登记和 GC
分配计数，RC 归零时照常由 `list_destroy` 释放 `data` 缓冲。元素全是堆引用
的元组（`elem_kind == 1`）仍走普通 `rc_alloc`（同形的 `pa_list_new_filled`），
因为出边必须被 GC 看见。实测 `bench/realistic/queue_sim.py` 每次
`simulate` 分配约 66 个 `tuple[int, int]`，`rc_link`/`rc_unlink` 合计占
profile 的 7.9%；这个提交让 `sort_struct` 快 11.9%。

### 字典 / 集合

字典是**开放寻址哈希表 + 插入顺序双向链表**：

- 存活条目用 `prev`/`next` 串成插入顺序的双向链表（`head`/`tail`），
  `index` 是 int32 开放寻址表：低 24 位 = entry 下标 + 1（0 为空槽），高 8 位 = 哈希标签
  （让探测不必读 32 字节的 entry 就能排除冲突），`0xFFFFFFFF` 是墓碑；查找先走索引；
  按序号遍历（`for k in d`）走 `order` 快照；
- `order` 是链表的下标快照，删除后失效（`ord_len = -1`），下一次
  `pa_dict_key_at` 时从链表重建；顺序遍历本身是 O(n)，这层重建不改变
  摊还代价，却让按序访问保持 O(1)；
- key 的哈希/判等类别放在 `key_kind`：int/bool 机器字、str 逐字节
  （FNV-1a）、float IEEE 值（`0.0` / `-0.0` 同键）、其他按机器字（9 = raw 或 BigInt）；
- `saw_heap`（0.302）是 sticky 堆标志：`key_own == val_own == 2` 且它为 0 时全部 entry 都是标量，
  destroy / gc_release / clear 跳过整条 entry 链游（只置不清，clear/new 归零）；
- `key_own` / `val_own` 决定 RC：写入前生成代码 retain 一份，更新/销毁
  时运行时释放；kind 2（unknown）释放走 `pa_rc_dec_unknown`，整数是空操作；
- 更新已有 key 时保留原来的 key 对象，释放调用方新传入的 key 引用；
- **删除是摊还 O(1)**：链表摘链，entry 原地变墓碑（`hash = 0`）挂进
  `free_head` 空闲链，索引槽置 -1；不 memmove、不整表重建，插入时优先
  复用墓碑。`pop` / `popitem` / `remove` / `discard` 都走这条路径，
  `popitem` 取链表尾（LIFO）；
- 索引装载按「存活 + 墓碑」算，超过 2/3 时重建（存活项过多则翻倍）；
  entries 不搬家，遍历顺序稳定。
- set 就是 `val_own = 0`、值恒 0 的 dict，复用同一套函数和 GC。
- `default_factory` 非 0 时是 `collections.defaultdict`：`d[k]` 缺失会按工厂
  造值、插入并返回；`get` / `in` 不触发。工厂只编码内置零参类型
  （int/float/bool/str/list/dict/set/tuple），任意 callable 需要运行期
  闭包调用协议，尚未支持；`dict_copy` 会继承工厂。
- 方法：`get` 走 get/get_or；`keys`/`values`/`items` 分配新 list（items
  的元素是二元组），元素按目标 list 的 kind retain；`update` 逐项复制，
  目标的 own 类别向源靠拢（源 unknown 则目标升级为 2），给每个键值补一份
  引用，避免源临时字典释放后悬空；`copy` 复制 own 类别后逐项 retain；
  `set.add/update` 复用 dict_set/update；`set.pop` 取最后一个插入项。

### 切片

`pa_list_slice` / `pa_str_slice` 接收 `(容器, start, stop, step)`，
缺省边界用 `INT64_MIN` 哨兵，运行时按 Python `slice.indices` 归一化：

- 正/负步长、负索引、越界夹取；`step == 0` 抛 ValueError；
- list/tuple 结果新建同 `elem_kind` 的列表，kind 1/2 元素按源类别逐个 retain；
- str 结果新建字节串，按字节复制；
- 结果是新堆对象，正常走 RC（exact-RC 模式下 range/str/struct 这类叶子不进 GC 链）。

`pa_list_slice_assign(dst, start, stop, step, src)` 处理写切片：
`step == 1` 时用 `memmove` 支持长度变化（替换 / 插入 / 删除），扩展切片
要求 `src->len` 与切片长度一致；写入时按来源种类 retain 新元素、
按 `dst->elem_kind` 释放被覆盖的旧元素（源是 kind 2 时目标提升为 2），
`src == dst` 先做快照。`pa_list_extend(dst, src)` 用于 `*args` 打包和
拷贝：按来源种类 retain，目标接入了 kind 2 源时同样提升自己的 kind。

### range

```c
typedef struct { int64_t start; int64_t stop; int64_t step; int64_t len; } PyAdamasRange;
```

`pa_range_new` 只分配这 32 字节负载，元素按 `start + i * step` 现算；`len`
在构造时算好，`len()` / 下标 / `in` / 归约都不物化。`list(r)` / `tuple(r)`
才建列表。range 是不可变堆对象，没有堆字段（出边为零），exact-RC 模式下按
`rc_leaf_untracked` 当叶子处理：不进 GC 链，只由 RC 释放。

### 用户对象

对象是编译器按类定义排出来的连续内存：

```
[32B RC 头][payload: +0 vtable 指针][字段 0..n-1，各 8B][动态属性槽（可选，8B）]
```

运行时只通过 `pa_obj_new` 分配，然后由生成代码紧接着把 `.LvtN` 地址写到 payload 偏移 0：

```c
void* pa_obj_new(int64_t size, void (*dtor)(void*), void (*gc_release)(void*));
```

0.694 起生成代码给后两个形参传 0；dtor/gcrel 不是分配实参了 —— `pa_rc_dtor_instance` /
`pa_rc_release_instance` 按 `payload[0] -> vt -> (vt-10)[8]/(vt-10)[9]` 从类元数据取。
分配全零：栈槽初值是 `0`；动态 `object`/`unknown` 域的 `None`/`True`/`False` 由降级边界装箱为规范单例盒（见 [dynamic-representation.md](dynamic-representation.md)），裸 `0` 表示整数 0。
析构器由 codegen 按类布局生成，只 `rc_dec` 堆类型字段；没有堆字段（也没有动态属性）的类
元数据里 dtor/gcrel 是 0。子类析构器包含父类字段，顺序与对象布局一致。

vtable 是静态数据，在 `.data.rel.ro` 里，由 codegen 按 `IRClass::vtable` 生成。
方法槽在模块内按名字全局分配，所有类的 vtable 等长，同名覆盖写同一个槽。
**vtable 前固定 10 个字的类元数据**（`meta = vt - 10`；0.531/0.693/0.694 逐步加长，旧文档的「5 字」已作废）：

| 字 | 内容 |
|---|---|
| meta[0] | MRO 元数据指针表（`.Lvtmro`，指向各类的 `.Lvtmeta`） |
| meta[1] | 模块内类编号 |
| meta[2] | vtable 自身 |
| meta[3] | 本类声明的槽表（`.Lvtown`） |
| meta[4] | 模块限定类名 |
| meta[5] | 动态属性槽偏移（0 = 没有） |
| meta[6] | dunder 槽表（`[__eq__, __lt__, __hash__, __del__, __str__, __repr__]`） |
| meta[7] | 跨模块稳定的类 id（限定名的 FNV-1a 64，0.531） |
| meta[8] | 实例 dtor（RC 归零时调用） |
| meta[9] | 实例 gcrel（GC 清扫时调用） |

`pa_isinstance` / `pa_is_named_class` 先查 RC 注册表确认是 `PYADAMAS_RC_INSTANCE`，再沿 MRO 判断；
`pa_super_lookup` 用实例真实 MRO 找 after 类之后第一个声明该槽的类，供零参 `super().m()` 动态分派。

### struct 值类型

`struct` 也是 `[RC 头][payload]`，payload 按 C 布局（字段偏移与宽度由声明决定），
分配全零。字段都是 C 数据，不持有 PyAdamas 堆引用，所以析构器为空；
赋值/传参/返回是整块 `memcpy`（`pa_struct_copy` 分配新副本），不是共享。

### 闭包

闭包负载是 `[code, n_caps, cell0, cell1…]`：

```c
void* pa_closure_new(int64_t code, int64_t n_caps);
```

- `code` 是静态代码地址，不是堆指针，析构时不 dec；
- `n_caps` 后面的每个 8 字节槽是一个 cell 指针；
- 析构器逐个 `rc_dec` cell，然后由 RC 头统一释放；
- 无捕获函数的闭包在 `.data.rel.ro` 里静态构造，rc = `0x80000000`（永生）。

cell 不是新的运行时类型，就是一个**单元素列表** `list[T]`：读 `l[0]`、
写 `l[0] = v`，元素所有权和析构完全复用列表规则。这样闭包不需要第二套
引用计数实现。

### 生成器

生成器帧是普通堆对象，kind 是精确的 `PYADAMAS_RC_OBJ_GEN`（13）。负载布局是
**固定 10 个字的帧头 + 槽区**（`PYADAMAS_GEN_HEADER` = 10；槽 `s` 在负载偏移 `8*(10+s)`，不是老文档的 6）：

```
[state][status][sent][out][resume][closing][kind][waiter][exc][cur][slot0..]
```

- `resume` 是状态机代码地址，`gen_run` 用 `void (*)(void*, int64_t)` 调用；
- `status`：0 未开始/挂起，1 已完成（槽位已释放），2 异常逃出（槽位已在
  展开时释放），3 awaiting，4 已排队；
- `kind`：0 生成器，`PYADAMAS_CORO_MAGIC` 协程，`PYADAMAS_AGEN_MAGIC` 异步生成器；
- `waiter` 是等待本对象的协程/gather/task（持有一个引用）；
- `exc` 是待注入的 `PyAdamasException*`；
- `cur` 是当前等待的 awaitable（借用观察指针，取消时用来解绑）；
- `out` 保存 yield/await 值或协程返回值，运行时读走后清零。

```c
void* pa_gen_new(int64_t n_slots, int64_t resume, int64_t release, int64_t kind);
int64_t pa_gen_next(void*);                  // 结束抛 StopIteration
int64_t pa_gen_next_opt(void*, int64_t* ok); // 结束写 ok=0
int64_t pa_gen_send(void*, int64_t sent);
int64_t pa_gen_send_opt(void*, int64_t sent, int64_t* ok); // yield from
int64_t pa_gen_throw(void*, PyAdamasExcValue*);
int64_t pa_gen_throw_opt(void*, int64_t exc, int64_t* ok); // yield from 转发
void    pa_gen_close(void*);
```

`gen_run` 用一层 C 级 handler 兜住逃出 resume 的异常：标记 `status=2`
后重新转抛，避免生成器对象销毁时把已经跑过的 `finally`/`__exit__`
再跑一遍；转抛前调用生成的 `gcrel`（`pa_gen_release_slots`）把帧槽
逐槽 `dec` 并清零，所以只要对象还被引用着，槽里的值也不会滞留。
`pa_gen_close` 的 finally 抛异常、`coro_step` / `agen_drive` 的异常
逃出路径同样处理。析构器（`gen_destroy`）释放帧里挂着的异常/等待者
引用，再调用 `pa_gen_finalize`：按挂起点快照执行清理并释放槽位，
清理期间抛出的异常被吞掉。`gcrel` 与 GC 清扫共用（幂等）：清扫不执行
Python 代码，逐槽读到非空值就 `dec` + 清零。

跨挂起的 handler 记录：yield/await 前 `pa_handler_suspend` 把它从全局栈
摘下（不 free），恢复时 `pa_handler_rearm` 重新压栈并记录临时值
水位，生成代码随后重新 `setjmp`；close 路径用 `pa_handler_free`
回收这些记录。

跨挂起的异常上下文：resume 入口 `pa_exc_enter` 把调用方的 `current_exc`
与 `exc_save_top` 压进运行时节点栈（两边都空时不压），再装上帧槽里
保存的那份；挂起/正常退出时 `pa_exc_leave` 把本帧的写回帧槽、换回
调用方那份。异常从 resume 逃出时，`gen_run` / `coro_step` /
`agen_drive` 按进入时记录的深度 `pa_exc_unwind` 退栈，避免 except 体
里的挂起把调用方的异常上下文带跑。

### 协程与事件循环

`async def` 复用生成器帧，`coro_step` 每次恢复后按 status 处理：

- `1`：把 `out` 里的返回值交给 waiter（或记为 `asyncio.run` 的结果）；
- `3`：`out` 是 awaitable，交给 `await_from_coro` 挂到事件循环；
- `2`：异常交给 waiter；等待者下次恢复时走注入分发，在帧内重新抛出。

awaitable 有七类（`PyAdamasAwait::kind`）：协程帧、sleep(1)/gather(2)/task(3)、异步生成器驱动(4)、
Future(5)、fd 等待(6)、wait_for(8)。协程/异步生成器/fd 只有一个
`waiter`；Future 和 Task 用 `waiters` 列表支持多个等待者，Future 另用
`callbacks` 列表保存
`add_done_callback` 注册的函数（完成时按注册顺序同步调用）；异步生成器
驱动对象用 `driver_sent`（asend 的值，跨事件循环持有引用）和
`driver_close`（aclose 模式）标记；内部 awaitable 完成时把结果写进帧槽
并置 `driver_await_result`，下一轮推进不再用 `driver_sent` 覆盖它；gather 把自己的引用挂在每个
子 awaitable 上，最后一个子任务完成时汇总结果。task 由 `loop_pending`
持有到完成，保存结果/异常供后续 await；`cancel()` 沿 `cur` 向下级联
（协程链/task/gather/future/sleep/fd 各有取消路径），再注入
`CancelledError`，各层 `finally` 照常执行。

直接 `await` 子协程仍在同一任务中执行：进入子协程及其向直接等待者交还结果或异常时，
事件循环优先续跑这条协程链，不递归调用 C 栈，也不在交接点让其他就绪任务插入。
因此，`async with` 的 `__aenter__` 成功后，父协程能在下一次真正挂起前安装清理处理器。
进入尚未成功时取消不执行 `__aexit__`。独立 Task、gather 和计时器仍走普通就绪队列。

异步生成器的驱动对象挂在就绪队列上一步步推进（不递归调用 resume 栈）：
拉起生成器 → 遇到 `yield` 就完成驱动对象并把值交给等待者；遇到
`await` 则把驱动对象挂到内部 awaitable 上，等它完成后把结果写回帧的
`sent`/`exc` 槽再重新入队。生成器结束抛 `StopAsyncIteration`，
`async for` 在自己的 handler 里捕获。`asyncio.run` 的循环：

```
就绪队列非空 → 取一个协程 step
否则有定时器 → 触发到期项；没有到期项就 nanosleep 到最近 deadline
两者都空且根协程未完成 → RuntimeError("event loop stalled")
```

根协程正常返回或抛错后，循环对仍在 `loop_pending` 中的协程型 Task 做一次快照，
请求取消并继续调度其清理代码（包括 `finally` 中的 `await`）。若清理阶段没有
可推进的事件，保留根协程原有的结果或异常，不用停滞错误覆盖它。

就绪队列、定时器表、`loop_pending` 和 `loop_fds` 都是 `list` 对象
并注册为 GC 根；`sleep` 用 `CLOCK_MONOTONIC` 毫秒定时。没有就绪任务时，
有 fd 等待就调用 `poll`（超时取最近定时器），否则 `nanosleep` 到
最近 deadline。根协程的异常在清空事件循环状态后设成 pending 并
longjmp 回同步调用点。GC 清扫和进程退出不跑析构器，但会单独释放挂在
帧 / Task / Future 上的 malloc 异常对象。

### 异常

> 旧口径（setjmp + handler 记录时代，0.287 前）已逐字归档 → [archive/runtime-setjmp-era.md](archive/runtime-setjmp-era.md)。

**现行默认路径是表驱动展开（Itanium LSDA + 自制 personality），不是 setjmp/longjmp。** 0.202 起默认生效，
`--no-zero-cost-exc` 可整程序回退到 setjmp 路径（见 [zero-cost-exceptions.md](zero-cost-exceptions.md)）。实现分四层：

| 层 | 文件 | 职责 |
|---|---|---|
| 降级 | `src/lower/exc.py` | 逐 try 判形状：非可挂起函数里符合条件的 try 收进 `zero_cost_tries`，发 `EhBegin`/`EhEnd`/`EhLandingPad`、finally 两份内联、`try.land.direct` 第二条入口（0.681 起，门控） |
| 后端 | `src/backend/asm.py` | `.cfi_personality`（0x9b + `DW.ref.pa_personality` 指针槽）/ `.cfi_lsda`（0x1b）/ `.gcc_except_table`：handler 形态是 catch-all（TType[1] = 4 字节 0 = null type_info，action = `(filter=1, next=0)`），纯 cleanup 形态是 `ttype=0xff`、没有 action/TType 表 |
| personality | `runtime/rt_personality.c` | 自包含的 LSDA 解码 + ABI 语义：phase 1 只判「handler / cleanup」（**不做异常类型匹配**，类型分派在 landing pad 里）；phase 2 安装 LP；`_UA_HANDLER_FRAME` 那次调用里跑方案 G 的帧清理；`_UA_FORCE_UNWIND` 只 CONTINUE、绝不 `SetIP` |
| 胶水 | `runtime/rt_eh.c` | `pa_eh_throw`（装进 `_Unwind_Exception` 抛）、`pa_eh_landing`/`pa_eh_land`、`pa_eh_done`、`pa_eh_rethrow`（重启 phase 1）、`pa_frame_unwind_to_cfa`（方案 G）、0.682–0.684 的 prep 入口 |

`runtime/rt_exc.c` 仍是异常对象、类型匹配、handler 记录栈、setjmp 路径的所有者；`rt_eh.c` 只把「抛」换成 `_Unwind`。
两套机制共用 `pending_exc` / `current_exc` / `current_exc_inst` / `pending_exc_args` / `exc_save_top` 全局；
LP 的分派代码与 setjmp 路径逐句相同（`pa_exc_matches` → `pa_exc_accept*` → `pa_exc_done`），全不匹配走
`pa_eh_rethrow` 重启 phase 1。匹配规则：内置父类表（KeyError → LookupError → Exception 等）+ 自定义异常按名
注册（`pa_exc_register`）；表外名字按 Exception 子类处理。

> 与旧设计文档的差异：[zero-cost-exceptions.md](zero-cost-exceptions.md) 的 Z3 小节写「把类型过滤放进 personality 的
> phase 1」，那是当时的候选方案；实际落地（0.192 起，CHANGELOG）是 landing pad 里链式 `pa_exc_matches` 分派 +
> 全不匹配 `pa_eh_rethrow` 重启 phase 1，personality 始终只判 handler / cleanup（LSDA 是 catch-all 形态）。

**抛走哪条路**：所有抛出点收口到 `exc_longjmp()`（含 C 运行时的 `pa_raise_c`）。它看 `pa_eh_depth`
（生成代码在零开销 try 保护区内 `pa_eh_enter` / `pa_eh_leave`，计数器支持嵌套）：`> 0` 走 `pa_eh_throw` + libgcc 展开；
`== 0` 走 `pa_frame_unwind(handler_top->frame)` + `_longjmp`。没人接时两条路都打印未捕获回溯后 `exit(1)`。

**永久走 setjmp 的例外**（设计降级，不是过渡状态；判据见 `src/lower/exc.py` 的 `collect_zero_cost_tries`）：

- 生成器 / 协程 / 异步生成器：整个函数排除（有 C 级 setjmp 兜底：`rt_gen.c` ×3、`rt_async.c`、`rt_agen.c`，抓不到 `_Unwind`）；
- `with` 在 try 体内：该 try 排除（with 用 setjmp 的 handler 记录保护 `__exit__`，与 `_Unwind` 混用实测 `__exit__` 不会被调用）。with 在 try 外照常可用：它自己仍走 setjmp 的 handler 记录，与零开销 try 无关；
- Win64：零开销路径只在 `gnu_cfi` 目标发射，Windows 仍走 setjmp 降级；未捕获回溯的 handler CFA 通过 SEH `_Unwind_Backtrace` 查询（`runtime/rt_debug.c`）；
- 富异常实例（有字段/方法的自定义异常）与多参 raise（`raise ValueError(a, b)`）：所在 try 排除（没有 `_Unwind` 版）；
- 没被 `collect_zero_cost_tries` 收进的 try（形状未覆盖）自动留在 setjmp 路径。

**raise 直接跳（0.682/0.684，opt-in）**：同一帧零开销 try 里，`raise C(...)` / `raise ValueError("x")` / `raise C`
可以跳过展开器，直接跳到该 try 的 `try.land.direct`（跳过 `EhLandingPad` + `pa_eh_land`）。实现是
`src/opt/exc.py`（紧跟内联、按块布局区间判据）+ 降级侧第二条入口。**门控 `PYADAMAS_EXC_DIRECT`，默认关**；
0.682/0.684 实测 10 万次真抛出：excbench 224 → 38 ms、值 raise 235 → 51 ms，默认关时生成代码逐字节不变。
只覆盖「单 handler、无 finally、非 `raise ... from` 真实 cause」的显式/值 raise；
裸 raise 在零开销区里被换成 `pa_eh_reraise`，仍然走展开器（不直接跳）。

**被跳过帧的局部引用回收（方案 G）**：`PyAdamasFrame` 记录头因此从 5 个字变成 **6 个字**
（`prev`/`n`/`scan_base`/`scan_words`/`scan_mask`/`cfa` + `slots[]`；`sizeof` 实测 48B 不含槽）。
personality 在 phase 2 的 `_UA_HANDLER_FRAME` 调用里、**安装 landing pad 之前**，用 `_Unwind_GetCFA(ctx)` 调
`pa_frame_unwind_to_cfa(target_cfa)`，逐帧按记录释放堆槽。停止条件用 `<=`：personality 拿到的 CFA 是
「handler 帧的直接被调帧」的 CFA（≈ handler 帧 call site 的 rsp），不是 handler 帧自己的 DWARF CFA。
**不能把释放挪进 landing pad**——LP 入口第一条 call 就会覆盖最近被跳过帧的记录（实测 5/5 个字被覆盖），
见 [exc-frame-cleanup.md](archive/exc-frame-cleanup.md) §3.2 / §5。setjmp 路径的 `pa_frame_unwind(target)` 保留（可挂起函数还在用）。

**异常对象与所有权**：`PyAdamasException`（`{type, message, cause, trace, phys, phys_extra, handler_cfa}`，
`sizeof` 实测 56B）、trace 链、`_Unwind` 展开包装（`PaEhExc`，`exception_cleanup` 释放）都是 **malloc，不入 RC/GC**。
但异常上的旁路载荷是 RC 对象且登记成 GC 根：`pending_exc_args`（多参 args 列表）与 `current_exc_inst`
（富异常实例）按「槽地址」注册到 `exc_root_slots`（`runtime/rt_exc.c` 的 `exc_gc_roots_ensure`），
raise → accept 之间触发主收集也不会被清掉。异常值 `PyAdamasExcValue`（`except as e` 绑定的对象）是
普通 RC/GC 对象（kind `OBJ_EXCVALUE`，`sizeof` 56B）。

**未捕获**：先打印函数级 `Traceback (most recent call last)`（`_Unwind_Backtrace` 查 codegen 注册的 PC 表），
再 `pyadamas: uncaught <type>: <message>` 后 `exit(1)`；0.494 起行号是抛出点真实行号，帧数受 `-O2` 内联影响
（逻辑帧未实现）。

**已知语义缺口**（对齐 CPython 时注意；详见 [compatibility.md](compatibility.md) 与 [exc-semantics.md](archive/exc-semantics.md)）：

- 隐式异常链 `__context__` **未实现**：except 体里再抛不会自动挂上下文；`e.__context__` / `__suppress_context__` 编译期显式报 `exception attribute '__context__' is not implemented yet`；
- `e.__traceback__` **不是属性**（同样显式报「未实现」）。traceback 本体 0.346 已落地：`sys.exc_info()` 返回 `(class, value, tb)`，tb 是 kind `OBJ_TB` 的 RC 对象，`__pa_tb_frames(tb)` 给 `list[(file, line, func)]`（门控 `PYADAMAS_LANG_GAPS` 关时帧链为空）；
- `e.args` 元素**全部是 str**（实测 `raise ValueError(123)` 的 `e.args[0] == "123"`）：多参 raise 先逐个 `str()` 再 join 成 message，而 CPython 保留原值；
- `raise X from Y` 的 `__cause__` 有；`raise X from None` 只做到「不设 cause」，没有 `__suppress_context__` 效果；
- `finally` 里再抛是「新异常取代原异常」，不会挂上下文。

## 函数表

> **口径：本节是 0.287 时代的常用函数汇总，不是完整清单。**
> 当前编译器在降级期把运行时调用写成 IR 的 `call.rt <名字>(...)`（`src/lower/ir.py` 的 `e_call_rt` / `e_call_rt_void`）；后端在 `src/backend/emit.py` 的通用 `call.rt` 路径按目标 ABI 装填实参、写回结果并发射 `call pa_xxx`，不做符号查找。
> 权威实现清单是 `runtime/rt_*.c` 中的 `pa_*` 导出函数；版本级新增/改动以 CHANGELOG 为准。下面没列到的函数不代表不存在。

### 列表

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_list_new` | `(i64 cap, i64 elem_kind) -> PyAdamasList*` | 建空表，容量至少 4；kind 3 表示元素种类未定，kind 2 的列表在第一次 append 时分配 `heap_bits` |
| `pa_list_new_filled` | `(i64 n, i64 elem_kind, i64 a, i64 b, i64 c, i64 d) -> PyAdamasList*` | 一次调用构造 n <= 4 的定长列表（元素已按值展开在寄存器里）；不建位图 |
| `pa_tuple_new_filled` | 同上 | 同形，但 `elem_kind == 0` 时走 `rc_alloc_untracked`，不进 GC 堆链 |
| `pa_list_append` | `(PyAdamasList*, i64 v, i64 heap) -> void` | 追加，满则翻倍 `realloc`；`heap` 是元素级堆标记（0 非堆 / 1 堆 / 2 unknown），用来维护 `heap_bits`；不隐式 retain |
| `pa_list_prep` | `(PyAdamasList*, i64 v, i64 vk, i64 owned) -> void` | 空表首次写入前定型并 retain（`owned` 非 0 则只定型） |
| `pa_list_get` | `(PyAdamasList*, i64) -> i64` | 负索引先加 `len`；越界抛 IndexError；返回借用。生成代码内联快路径，只有越界才进来 |
| `pa_list_set` | `(PyAdamasList*, i64, i64) -> void` | 同上，写入；按 elem_kind 释放旧元素（kind 2 走注册表，覆盖路径不读 `heap_bits`）。生成代码内联快路径，运行期 elem_kind 决定是否释放 |
| `pa_list_set_len` | `(PyAdamasList*, i64) -> void` | 改 `len`；按 elem_kind 释放被截掉的元素 |
| `pa_list_extend` | `(PyAdamasList* dst, PyAdamasList* src) -> void` | 追加 src 全部元素；按来源种类 retain，dst 原本是 kind 1 而源是 kind 2 时提升为 2，`src == dst` 先快照 |
| `pa_list_repeat` | `(PyAdamasList*, i64) -> PyAdamasList*` | n 次重复；一次分配后按 `elem_kind` retain 追加，负次数返回空表 |
| `pa_list_sum_i64` | `(PyAdamasList*, i64 start) -> i64` | O2 归约；AVX2 4×int64 累加（按 uint64 回绕），否则标量 |
| `pa_list_sum_f64` | `(PyAdamasList*, f64 start) -> f64` | `--fast-math` + O2 时 AVX2 4 路 double 分组求和；否则标量顺序 |
| `pa_list_min_i64` / `max_i64` | `(PyAdamasList*) -> i64` | O2 归约；AVX2 compare+blend，空表抛 ValueError |
| `pa_list_slice_assign` | `(PyAdamasList*, i64, i64, i64, PyAdamasList*) -> void` | 切片赋值；step 1 支持长度变化 |
| `pa_str_to_list` | `(PyAdamasStr*) -> PyAdamasList*` | 按字节拆成 list[str]，每字符新串 |
| `pa_bytes_to_list` | `(PyAdamasStr*) -> PyAdamasList*` | 按字节拆成 list[int]（0..255），`for c in b"..."` 用 |
| `pa_range_new` | `(i64 start, i64 stop, i64 step) -> PyAdamasRange*` | 分配惰性 range（只存边界与 len）；step 0 抛 ValueError |
| `pa_range_len` / `pa_range_get` / `pa_range_contains` | `(PyAdamasRange*[, i64]) -> i64` | `len` / 下标 / `in`，越界 panic |
| `pa_range_sum_i64` / `sum_f64` / `min_i64` / `max_i64` / `any` | `(PyAdamasRange*, i64 start) -> i64` 或 `(PyAdamasRange*) -> i64/f64` | 归约，不物化 |
| `pa_range_first` / `pa_range_step` / `pa_range_stop` / `pa_range_eq` | `(PyAdamasRange*) -> i64` | 迭代边界与相等比较 |

### 字典 / 集合

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_dict_new` | `(i64 key_kind, i64 key_own, i64 val_own, i64 hash_slot, i64 eq_slot) -> PyAdamasDict*` | 空表，初始 8 槽；set 传 `val_own = 0`。`hash_slot`/`eq_slot` ≥ 0 时类键的哈希/相等走 vtable（`__hash__`/`__eq__`），-1 表示按 `key_kind` 走内建哈希 |
| `pa_dict_set` | `(PyAdamasDict*, i64 key, i64 val) -> void` | 插入/更新；更新时释放新 key 引用并 dec 旧 value |
| `pa_dict_get` | `(PyAdamasDict*, i64 key) -> i64` | 缺失抛 KeyError；defaultdict 设了工厂时先造默认值、插入再返回。返回借用 |
| `pa_dict_set_default_factory` | `(PyAdamasDict*, i64 factory) -> void` | 设置 defaultdict 的内置工厂编码（0 = 普通 dict） |
| `pa_dict_contains` | `(PyAdamasDict*, i64 key) -> i64` | `in` 用，返回 0/1 |
| `pa_dict_key_at` | `(PyAdamasDict*, i64 index) -> i64` | 按插入顺序取 key，遍历用（order 快照失效时先重建） |
| `pa_dict_val_at` | `(PyAdamasDict*, i64 index) -> i64` | 按插入顺序取 value，遍历用 |
| `pa_dict_get_or` | `(PyAdamasDict*, i64 key, i64 def) -> i64` | 缺失返回默认值 |
| `pa_dict_keys` | `(PyAdamasDict*) -> PyAdamasList*` | 新 list，按插入顺序装 key |
| `pa_dict_values` | `(PyAdamasDict*) -> PyAdamasList*` | 新 list，按插入顺序装 value |
| `pa_dict_items` | `(PyAdamasDict*) -> PyAdamasList*` | 新 list，元素是 `(key, value)` 二元组 |
| `pa_dict_update` | `(PyAdamasDict*, PyAdamasDict*) -> void` | 逐项复制；先 retain，再 dict_set |
| `pa_dict_copy` | `(PyAdamasDict*) -> PyAdamasDict*` | 同所有权类别的浅拷贝（match 的 `**rest`） |
| `pa_dict_pop` | `(PyAdamasDict*, i64 key, i64 has_default, i64 def) -> i64` | 删除并返回值；缺失且有默认值返回默认值，否则抛 KeyError |
| `pa_dict_popitem` | `(PyAdamasDict*) -> PyAdamasList*` | 删除最后插入项，返回 `(key, value)` 二元组 |
| `pa_dict_pop_last` | `(PyAdamasDict*) -> i64` | 删除最后插入项并返回 key（set.pop） |
| `pa_dict_remove` | `(PyAdamasDict*, i64 key, i64 missing_ok) -> void` | remove/discard；缺失时抛 KeyError 或按 missing_ok 忽略 |
| `pa_dict_clear` | `(PyAdamasDict*) -> void` | 释放全部 key/value 引用并清空表 |
| `pa_list_contains` | `(PyAdamasList*, i64 value, i64 cmp_kind) -> i64` | list/tuple 的 `in`；0 int / 1 str / 2 float / 3 raw |
| `pa_str_contains` | `(PyAdamasStr*, PyAdamasStr*) -> i64` | 子串查找 |
| `pa_list_slice` | `(PyAdamasList*, i64 start, i64 stop, i64 step) -> PyAdamasList*` | 新列表；kind 1 元素 retain |
| `pa_str_slice` | `(PyAdamasStr*, i64 start, i64 stop, i64 step) -> PyAdamasStr*` | 新字节串 |

### 模式匹配

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_isinstance` | `(void*, i64 class_id) -> i64` | unknown 值是不是该类或子类；查 RC 注册表，原始整数安全返回 0 |
| `pa_is_named_class` | `(void*, str* qualname) -> i64` | 按「模块.类」限定名沿 MRO 匹配，跨模块类模式用 |
| `pa_super_lookup` | `(void*, after_cid, slot, str* name) -> fnptr` | 沿实例真实 MRO 找 after 类之后的下一实现 |
| `pa_is_exc` | `(void*, str* type) -> i64` | unknown 值是不是异常值且类型匹配（含自定义异常父子关系） |
| `pa_is_seq` | `(void*) -> i64` | 是不是 list/tuple 载体（序列模式的前置检查） |
| `pa_is_dict` | `(void*) -> i64` | 是不是 dict/set 载体（映射模式的前置检查） |
| `pa_is_str` / `pa_is_complex` | `(void*) -> i64` | unknown 值上的 `str()` / `complex()` 类型模式 |
| `pa_str_eq_unknown` / `pa_complex_eq_unknown` | `(void*, lit*) -> i64` | unknown 值上的字符串/复数模式比较 |
| `pa_dict_copy` | `(PyAdamasDict*) -> PyAdamasDict*` | `**rest` 的浅拷贝，随后用 `dict_remove` 删掉已匹配 key |

静态字符串字面量 rc 为 `0x80000000`（永生），不进 GC 堆链；模块入口先调用
`pa_register_literals` 把它们登记进 RC 索引，unknown 类型检查才能安全
确认「这个机器字确实指向 PyAdamasStr」。紧接着还要调
`pa_static_strs_init` 填好 256 项驻留表——单字节 ASCII 字面量在生成代码里
直接索引 `pa_char_tab`，函数体执行前这张表必须是有效的。

类模式的字段仍按编译期偏移直接 `field.get`：子类沿用父类字段前缀，所以模式类
自身的字段偏移对所有子类实例都成立。

### 异常

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_handler_push` | `() -> handler*` | 压入 handler 记录，保存临时栈水位与帧栈顶（setjmp 路径） |
| `pa_handler_leave` | `(handler*) -> void` | 弹出记录并 `rc_cleanup` 到水位 |
| `pa_handler_discard` | `(handler*) -> void` | 只弹出记录，不清临时值（提前退出用） |
| `pa_frame_unwind` | `(PyAdamasFrame* target) -> void` | setjmp 路径：释放 target 之上所有帧记录的堆槽引用 |
| `pa_frame_unwind_to_cfa` | `(uintptr_t target_cfa) -> void` | 表驱动路径（方案 G）：personality phase 2 在 handler 帧调用，释放 `cfa <= target` 的帧记录 |
| `pa_eh_throw` | `(PyAdamasException*) -> i32` | 表驱动抛出：装进 `_Unwind_Exception` 后调 `_Unwind_RaiseException`；返回 `PA_EH_UNCAUGHT` / `PA_EH_FATAL`，成功时控制已交给 LP、不返回 |
| `pa_eh_landing` | `(void* unwound) -> PyAdamasException*` | LP 入口：把展开包装里的异常搬回全局状态（外来异常返回 NULL） |
| `pa_eh_land` | `(void* unwound) -> void` | `pa_eh_landing` + `pa_eh_done`；外来异常 panic（生成代码 LP 入口调） |
| `pa_eh_done` | `() -> void` | 删除展开包装（幂等；异常本体不在这里释放） |
| `pa_eh_rethrow` | `() -> void` | LP 分发全不匹配：重抛同一个异常、重启 phase 1（noreturn） |
| `pa_eh_raise_prep` / `pa_eh_raise_prep_value` / `pa_eh_raise_prep_instance` | `(...) -> PyAdamasException*` | 0.682–0.684 直接跳路径的「构造异常 + 设全局 + 写约定槽位」，**不抛** |
| `pa_eh_raise` / `pa_eh_raise_value_from` / `pa_eh_reraise` | `(...) -> void` | 表驱动抛出入口（prep + `pa_eh_throw`；noreturn） |
| `pa_eh_enter` / `pa_eh_leave` | `() -> void` | 进入 / 离开零开销 try 保护区，维护 `pa_eh_depth`（计数器，支持嵌套） |
| `pa_exc_matches` | `(str* type) -> i64` | 当前异常是否属于该类型（内置父类表 + 自定义异常注册表） |
| `pa_exc_accept` | `() -> str*` | pending 转 current，返回消息新字符串 |
| `pa_exc_accept_value` | `() -> excval*` | pending 转 current，返回异常值（`except as e`） |
| `pa_exc_value_new` | `(str* type, str* msg) -> excval*` | 构造异常值，msg 为 NULL 表示无参数 |
| `pa_exc_value_from_exc` | `(PyAdamasException*) -> excval*` | 从控制流异常复制一个值对象 |
| `pa_exc_from_value` | `(excval*) -> PyAdamasException*` | 转成 malloc 的 pending 异常 |
| `pa_exc_value_args` | `(excval*) -> tuple*` | `e.args`（借用；元素全是 str） |
| `pa_exc_value_str` | `(excval*) -> str*` | `str(e)` / `print(e)` 的消息字符串 |
| `pa_raise_value` | `(excval*) -> void` | 抛异常值（noreturn） |
| `pa_raise_value_from` | `(excval*, excval*|0) -> void` | 抛异常值并设置 cause（noreturn） |
| `pa_exc_value_cause` | `(excval*) -> excval*` | `e.__cause__`，没有返回 NULL |
| `pa_exc_register` | `(str* child, str* parent) -> void` | 自定义异常类的父子关系注册 |
| `pa_exc_done` | `() -> void` | 释放 current，恢复上一层异常上下文 |
| `pa_exc_clear` | `() -> void` | 抑制并释放 pending |
| `pa_exc_reraise` | `() -> void` | 继续向外展开（setjmp 路径；noreturn） |
| `pa_exc_take_value` | `() -> excval*` | pending 复制成异常值并清空（finally 跨挂起保存待重抛异常） |
| `pa_exc_reraise_value_if` | `(excval*) -> void` | 非空时抛出该异常值，空则返回（finally 结束后的重抛） |
| `pa_exc_type_name` | `() -> str*` | pending 的类型名新字符串 |
| `pa_exc_message` | `() -> str*` | pending 的消息新字符串 |
| `pa_exc_info` | `() -> tuple*` | `sys.exc_info()`：`(class, excval, tb)`；不在 except 体内返回 `(None,None,None)`（0.346） |
| `pa_tb_frames` | `(void* tb) -> list*` | `__pa_tb_frames(tb)`：`list[(file, line, func)]`，外→内；门控 `PYADAMAS_LANG_GAPS` 关时为空 |
| `pa_raise` | `(str* type, str* msg) -> void` | 设置 pending 后 `exc_longjmp`：`pa_eh_depth > 0` 走 `_Unwind`，否则 longjmp（noreturn） |
| `pa_reraise` | `() -> void` | bare raise：重抛 current（零开销区里对应 `pa_eh_reraise`；noreturn） |
| `pa_raise_c` | `(const char*, const char*) -> void` | 运行时错误入口，与生成代码抛出共用 `exc_longjmp`（noreturn） |

### 模块

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_import_module` | `(i64* ready, void (*init)(void)) -> void` | 惰性初始化：ready 为 0 时置 1 并调用模块 init |
| `pa_gc_add_roots` | `(void** roots, i64 n) -> void` | 追加根表；入口先 `gc_init`，被导入模块在 init 入口追加 |

模块全局是普通静态槽，由生成代码导出；`init` 是模块顶层生成的
`void(void)`，返回前不释放模块全局、不 shutdown。入口函数负责
`GcShutdown` / `RcShutdown`。

### 内置模块 math / sys

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_math_sqrt` 等 | `(double) -> double` | sqrt/fabs/sin/cos/tan/log/log2/log10/exp；域错误抛 ValueError |
| `pa_math_floor/ceil` | `(double) -> i64` | Python 的 floor/ceil 返回 int |
| `pa_math_pow/fmod` | `(double, double) -> double` | libm 包装；fmod 除零抛 ValueError |
| `pa_sys_set_args` | `(i64 argc, char** argv) -> void` | 生成 `main` 初始化 argv，列表立即可注册为 GC 根 |
| `pa_sys_argv` | `() -> list*` | 借用全局 argv 列表 |
| `pa_sys_exit` | `(i64 code) -> void` | 直接 `exit(code)`，noreturn |

### random / os / subprocess

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_random_new` | `(i64 seed) -> random*` | 分配 MT19937 状态；seed 为 `INT64_MIN` 时用时间 + pid 播种 |
| `pa_random_seed` | `(random*, i64 seed) -> void` | 按 CPython 的 seed(int, version=2) 重新播种 |
| `pa_random_next` | `(random*) -> f64` | `genrand_res53`，与 CPython `random()` 逐位一致 |
| `pa_random_randint` | `(random*, i64 a, i64 b) -> i64` | `a + _randbelow(b - a + 1)`；空区间抛 ValueError |
| `pa_random_choice` | `(random*, list*) -> i64` | 返回借用元素；空序列抛 IndexError |
| `pa_random_uniform` | `(random*, f64 a, f64 b) -> f64` | `a + (b - a) * random()` |
| `pa_random_shuffle` | `(random*, list*) -> void` | 原地 Fisher-Yates，与 CPython 交换顺序一致 |
| `pa_random_g*` | 同上但不带 random* | 模块级函数共用一把静态全局 RNG（不在 GC 链上） |
| `pa_os_mkdir/rmdir/remove/rename` | `(str*, ...) -> void` | 失败抛 OSError 子类（ENOENT→FileNotFoundError 等） |
| `pa_os_getcwd` | `() -> str*` | 新字符串 |
| `pa_os_cpu_count` | `() -> i64` | `_SC_NPROCESSORS_ONLN` |
| `pa_os_listdir` | `(str*) -> list*` | 新 list[str]，按 `os.listdir` 顺序 |
| `pa_os_getenv` | `(str* name, str* def) -> str*` | 缺失返回 `def`；编译器默认传空串 |
| `pa_os_path_join` | `(list*) -> str*` | posixpath.join 语义；参数是字符串列表 |
| `pa_os_path_exists/isdir/isfile` | `(str*) -> i64` | access/stat，返回 0/1 |
| `pa_os_path_basename/dirname/normpath/abspath/expanduser` | `(str*) -> str*` | posixpath 对应函数 |
| `pa_os_path_splitext` | `(str*) -> list*` | `(root, ext)` 二元组（list 表示） |
| `pa_subprocess_run` | `(list* argv, i64 capture, i64 text, f64 timeout, i64 check) -> proc*` | fork/execvp + 管道捕获；timeout < 0 表示不超时；超时 SIGKILL 后抛 TimeoutExpired；check 且 rc≠0 抛 CalledProcessError |
| `pa_subprocess_returncode` | `(proc*) -> i64` | 正常退出取退出码，被信号终止取负信号号 |
| `pa_subprocess_stdout/stderr` | `(proc*) -> str*` | 新字符串；未捕获时为空串 |

### time / file / itertools / collections / json

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_time_time` | `() -> f64` | `CLOCK_REALTIME`，秒 |
| `pa_time_monotonic` | `() -> f64` | `CLOCK_MONOTONIC`，秒 |
| `pa_time_perf_counter` | `() -> f64` | 单调高精度时钟，秒 |
| `pa_time_sleep` | `(f64) -> void` | `nanosleep`；负值按 0 |
| `pa_file_open` | `(str* path, i64 fd, str* mode, i64 buffering, i64 newline, i64 closefd) -> file*` | `fd >= 0` 时包装已有描述符；文本模式默认 UTF-8 |
| `pa_file_config` | `(file*, str* enc, str* errors) -> void` | 设置编码/错误策略 |
| `pa_file_read/readline/readlines` | `(file*, i64 n/hint) -> str*/list*` | 文本读取；`readlines` 返回 list[str] |
| `pa_file_write/writelines` | `(file*, str*/list*) -> i64/void` | 写入；返回写入字节数 |
| `pa_file_seek/tell/truncate` | `(file*, i64, ...) -> i64` | 定位/截断 |
| `pa_itertools_chain` | `(list*, list*, i64 elem_kind) -> list*` | 拼接两个 list；`islice` 在降级期展开，无运行时入口 |
| `pa_itertools_repeat` | `(i64 v, i64 n, i64 elem_kind) -> list*` | n 个 v |
| `pa_collections_counter` | `(list*, i64 key_kind, i64 key_own) -> dict*` | 计频，返回 dict |
| `pa_collections_most_common` | `(dict*, i64 n) -> list*` | `(key, count)` 按 count 降序，稳定 |
| `pa_json_dumps` | `(i64 v, str* desc) -> str*` | 按编译期类型描述符序列化 |
| `pa_json_loads` | `(str* text, str* desc) -> i64` | 按描述符解析；类型不匹配抛 ValueError |

### struct / datetime / pathlib / deque

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_struct_new` | `(i64 size) -> void*` | 分配 `[RC 头][payload]`，字段清零 |
| `pa_struct_copy` | `(void* src, i64 size) -> void*` | 分配新副本并整块 memcpy |
| `pa_date_new/pa_datetime_new` | `(i64 y, i64 mo, i64 d[, i64 h, i64 mi, i64 s]) -> datetime*` | 构造；日期按实际月份天数校验（含闰年） |
| `pa_datetime_now` | `(i64 is_date) -> datetime*` | `date.today()` / `datetime.now()` |
| `pa_datetime_field` | `(dt*, i64 idx) -> i64` | year/month/day/hour/minute/second/weekday |
| `pa_datetime_isoformat/strftime` | `(dt*, ...) -> str*` | ISO 文本 / `strftime` |
| `pa_datetime_replace` | `(dt*, list* fields) -> datetime*` | 替换字段，返回新对象 |
| `pa_datetime_add_delta/diff` | `(dt*, td*, i64 sub)` / `(dt*, dt*)` | 日期 ± timedelta、日期相减得 timedelta |
| `pa_datetime_cmp` | `(dt*, dt*) -> i64` | 按值比较 |
| `pa_timedelta_new` | `(i64 days, i64 seconds, i64 microseconds) -> timedelta*` | 规范化成 days/seconds/microseconds |
| `pa_timedelta_field` | `(td*, i64 idx) -> i64` | 0 days / 1 seconds / 2 microseconds |
| `pa_timedelta_total_seconds` | `(td*) -> f64` | `total_seconds()` |
| `pa_timedelta_cmp` | `(td*, td*) -> i64` | -1 / 0 / 1 |
| `pa_timedelta_add/sub` | `(td*, td*) -> td*` | 加减，返回新对象 |
| `pa_timedelta_mul/neg` | `(td*, i64) -> td*` / `(td*) -> td*` | 乘整数、取负 |
| `pa_timedelta_floordiv_int/truediv_int` | `(td*, i64) -> td*` | 除以整数 |
| `pa_timedelta_floordiv_td/truediv_td` | `(td*, td*) -> i64` / `f64` | timedelta 相除 |
| `pa_timedelta_str` | `(td*) -> str*` | `str(timedelta)`，与 CPython 对齐 |
| `pa_path_new/str/join` | `(str*) -> path*` / `(path*) -> str*` / `(path*, str*) -> path*` | 构造、转字符串、`/` 拼接 |
| `pa_path_name/stem/suffix/parent/parts` | `(path*) -> str*/path*/list*` | 取路径成分 |
| `pa_path_exists/is_file/is_dir/is_absolute` | `(path*) -> i64` | 查文件系统 / 绝对路径判断 |
| `pa_path_read_text/write_text` | `(path*) -> str*` / `(path*, str*) -> i64` | 文本读写 |
| `pa_path_read_bytes/write_bytes` | `(path*) -> bytes*` / `(path*, bytes*) -> i64` | 字节读写（0.144） |
| `pa_path_iterdir/glob/mkdir` | `(path*, ...) -> list*/i64` | 列目录、通配、建目录 |
| `pa_path_unlink/rmdir/with_suffix` | `(path*, ...) -> i64/path*` | 删除、替换后缀 |
| `pa_path_relative_to/resolve/absolute/touch` | `(path*, ...) -> path*/i64` | 路径运算与建空文件（0.144） |
| `pa_deque_new/from_list` | `(i64 maxlen) -> deque*` / `(list*, i64 maxlen) -> deque*` | 构造；maxlen 0 表示无界 |
| `pa_deque_append/appendleft` | `(dq*, v, ...) -> void` | 两端入队，按元素所有权 retain |
| `pa_deque_pop/popleft` | `(dq*) -> v` | 两端出队 |
| `pa_deque_len/maxlen/get/set` | `(dq*, ...) -> i64/v` | 长度、容量、下标读写 |
| `pa_deque_rotate/clear/extend/extendleft` | `(dq*, ...) -> void` | 轮转、清空、批量追加 |
| `pa_deque_to_list` | `(dq*) -> list*` | 物化成 list |
| `pa_deque_remove/count/index/insert/reverse/copy` | `(dq*, ...) -> ...` | 0.144 补齐的序列方法 |

### re

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_re_compile` | `(str* pat, i64 flags) -> regex*` | 编译 Pattern；语法错误抛 ValueError |
| `pa_re_search_str` | `(str* pat, str* text, i64 flags, i64 mode) -> match*` | mode 0 search / 1 match / 2 fullmatch；无匹配返回 0 |
| `pa_re_search` | `(regex*, str* text, i64 mode) -> match*` | Pattern 方法；无匹配返回 0 |
| `pa_re_findall_str` / `pa_re_findall` | `(...) -> list*` | 返回 `list[str]`，元素是整段匹配 |
| `pa_re_sub_str` / `pa_re_sub` | `(...) -> str*` | 替换；`\1`..`\9` 引用分组 |
| `pa_re_split_str` / `pa_re_split` | `(...) -> list*` | 按匹配切分，不含捕获组 |
| `pa_re_escape` | `(str*) -> str*` | 转义正则元字符与空白 |
| `pa_re_group` / `groups` / `start` / `end` / `span` | `(match*, i64 n) -> ...` | Match 方法；未匹配分组 `group` 返回空串，`start`/`end` 返回 -1 |

### 对象

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_obj_new` | `(i64 size, dtor, gc_release) -> void*` | `rc_alloc` 分配 kind `INSTANCE` 的 payload，全零；`size < 8` panic。0.694 起生成代码传 dtor/gcrel = 0（实际 dtor/gcrel 在类元数据 `meta[8]/[9]`） |

### 生成器

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_gen_new` | `(i64 n_slots, i64 resume, i64 release, i64 kind) -> void*` | 分配 kind `OBJ_GEN` 的堆帧（帧头 10 字，槽从 `8*(10+s)` 起）；`kind`：0 生成器 / `PYADAMAS_CORO_MAGIC` 协程 / `PYADAMAS_AGEN_MAGIC` 异步生成器 |
| `pa_gen_next` | `(void*) -> i64` | 恢复并取下一个值；结束抛 StopIteration |
| `pa_gen_next_opt` | `(void*, i64* ok) -> i64` | for 循环用：结束写 `ok=0`，不抛异常 |
| `pa_gen_send` | `(void*, i64) -> i64` | 把值送到 `x = yield v` |
| `pa_gen_send_opt` | `(void*, i64, i64* ok) -> i64` | `yield from` 用：转发 send，结束写 `ok=0`；非生成器帧报 TypeError |
| `pa_gen_throw` | `(void*, excval*) -> i64` | `gen.throw(exc)`：异常转成帧内注入并恢复；已结束则把异常抛给调用方 |
| `pa_gen_throw_opt` | `(void*, i64 exc, i64* ok) -> i64` | `yield from` 的 throw 转发：子生成器结束写 `ok=0` 并返回它的 return 值；没接住则异常在外层挂起点抛出 |
| `pa_gen_close` | `(void*) -> void` | 跑挂起点清理；异常向外传 |
| `pa_gen_finalize` | `(void*) -> void` | 引用计数归零时清理；异常吞掉 |
| `pa_handler_suspend` | `(void*) -> void` | yield/await：把 handler 记录从全局栈摘下 |
| `pa_handler_rearm` | `(void*) -> void` | 恢复：重压记录并更新临时值水位与帧栈顶 |
| `pa_handler_free` | `(void*) -> void` | close：释放挂起的记录 |
| `pa_coro_rethrow` | `(void*) -> void` | 在 resume 帧里抛出注入异常（noreturn） |
| `pa_asyncio_run` | `(void* coro) -> i64` | 跑事件循环到根协程结束，返回结果或抛异常 |
| `pa_asyncio_sleep` | `(double) -> void*` | 创建毫秒定时 awaitable |
| `pa_asyncio_wait_for` | `(void* aw, f64 secs) -> void*` | `asyncio.wait_for`：可等待对象 + 超时竞速（awaitable kind 8） |
| `pa_asyncio_gather` | `(list*, i64) -> void*` | 创建 gather awaitable（不接管参数列表）；第二参数是结果元素的 RC 类别（0 裸值 / 1 堆引用 / 2 unknown） |
| `pa_asyncio_create_task` | `(void* coro, i64 kind) -> void*` | 立即调度协程，返回 task awaitable；`kind` 是结果元素的 RC 类别（0 裸值 / 1 堆引用 / 2 unknown）；Task 可被多个协程同时 await |
| `pa_asyncio_task_done` | `(void*) -> i64` | 任务是否结束 |
| `pa_asyncio_task_cancel` | `(void*) -> i64` | 请求取消；解绑当前 awaitable 并注入 CancelledError |
| `pa_asyncgen_anext` | `(void*) -> void*` | 创建异步生成器的 `__anext__` 驱动对象 |
| `pa_asyncgen_asend` | `(void*, i64) -> void*` | `asend(v)` 驱动对象，v 的引用转交驱动 |
| `pa_asyncgen_aclose` | `(void*) -> void*` | `aclose()` 驱动对象，走 close 分发或注入 GeneratorExit |
| `pa_asyncgen_athrow` | `(void*, excval*) -> void*` | `athrow(exc)` 驱动对象，在挂起点注入异常 |
| `pa_asyncio_future_new` | `() -> void*` | 创建 Future（多等待者、回调列表） |
| `pa_future_set_result` | `(void*, i64) -> void` | 设置结果并唤醒全部等待者 |
| `pa_future_set_exception` | `(void*, str*) -> void` | 设置失败（类型 `Exception`、消息字符串），唤醒等待者并跑回调 |
| `pa_future_add_callback` | `(void*, i64 fn) -> void` | 注册完成回调；已完成则立即同步调用 |
| `pa_call1` | `(void* fn, i64 arg) -> void` | 跳板：按闭包 ABI 调用单参数 PyAdamas 函数值 |
| `pa_future_result` | `(void*) -> i64` | 取结果；未完成抛 RuntimeError，失败抛异常副本 |
| `pa_future_exception` | `(void*) -> str*` | 失败消息；成功返回 NULL |
| `pa_future_cancel/done/cancelled` | `(void*) -> i64/bool` | Future 状态 |
| `pa_asyncio_task_result/exception/cancelled` | `(void*) -> i64/str*` | Task 结果与状态 |
| `pa_asyncio_wait_fd` | `(i64 fd, i64 write) -> void*` | 创建 fd 等待对象，事件循环用 poll 唤醒 |

### 引用计数

**生成代码已经不再 `call pa_rc_inc` / `pa_rc_dec` 了。** 后端在 `src/backend/emit.py` / `emit_alu.py` 等对
RC inc/dec/mark/cleanup 有专用发射，结构照抄
`rt_internal.h` 里的 `pa_rc_inc_fast` / `pa_rc_dec_fast`：只有慢路径才
`call pa_rc_inc_slow` / `pa_rc_dec_slow`。inc 的内联判据是 NULL、永生字面量
（`rc == 0x80000000`，直接跳过）、`rc <= 0`（走慢路径报错）；dec 是 NULL、
`pa_gc_phase_fast != 0`（收集中只登记边，不能重入释放）、永生、以及
`rc <= 1`（归零必须走慢路径真正释放）。内联路径只读 `-16(%p)` 这一个头字段
（0.695 头压到 32 字节后，`rc` 在负载指针前 16 字节、头在 `p-32`；旧口径的 `-48` 偏移已全部清除；
codegen 的字符串/闭包字面量预置头也同步压到 32 字节，`rc`/`size` 用 `.long`）。统计模式只在运行时函数的内联版
（`*_fast`）里当慢路径判据，生成代码不查它。实测这四个函数在
queue_sim / str_build 的 perf 采样里分别占 8.2%/11.4%（cleanup）、
4.0%/3.0%（inc）、4.2%/3.7%（dec），而函数体本身只有 3~6 条指令——call/ret +
被调用者保存的开销比它们干的活还大。

`pa_rc_mark` 内联得更彻底：它就是 `return temp_len;`，生成代码一条
`movq temp_len(%rip), %rax` 顶掉一次 call。`pa_rc_cleanup` 只内联「水位没变就
直接返回」这条最常见的出口，其余整体交给原函数。慢路径落回运行时函数时
**必须**补 `spill_fp_slots` / `reload_fp_slots`：xmm 全是 caller-saved，慢路径
可能触发析构函数，不落盘就会被冲掉。

运行时自己的 `.c` 里也走内联：头文件把 `pa_rc_inc` / `pa_rc_dec` 宏成
`*_fast`，只有 `rt_core.c`（`PA_RC_NO_INLINE`）提供外部实体符号——C 的
`static inline` 不产生外部符号，所以生成代码调的那两个符号必须单独定义一次。
快路径只碰 `h->rc` 和两个全局别名，编译器能把整个判断序列摊在调用点。

**临时值栈**：全局 `void** temp_stack; int64_t temp_len, temp_cap;`。
`pa_rc_temp(p)` 入栈但**不增加计数**——栈接管的是产生者本来就持有的那一个
引用（永生对象直接跳过，不入栈）；`pa_rc_mark()` 直接 `return temp_len;`，
`pa_rc_cleanup(mark)` 把水位弹到 mark 并逐个 `dec`，水位相等时一次比较就返回
（实测 65.6 万次 cleanup 里至少 10 万次是空操作），mark 越界才 panic。
`pa_rc_temp_take(p)` 把栈上那个新值**取走**、所有权转给槽/字段/返回值，之后
cleanup 不再释放它：先看栈顶（容器构造时「刚 push 就 take」是主流模式），
不中再从 `temp_len-2` 往前找，命中就与栈顶交换。`pa_rc_temp_unknown(v)` 是
unknown 值的版本：先查 RC 索引确认是堆对象，才入栈。

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_rc_inc` | `(void*) -> void` | 引用 +1；空指针和永生字面量跳过（运行时内部走 `pa_rc_inc_fast` 内联） |
| `pa_rc_inc_slow` | `(void*) -> void` | 慢路径：统计计数、NULL、`rc <= 0` 报错 |
| `pa_rc_inc_unknown` | `(i64) -> i64` | unknown 值按堆注册表保守 retain；不是堆指针就什么也不做（先按 `< 65536` 排除小整数） |
| `pa_rc_dec_unknown` | `(i64) -> void` | unknown 值按堆注册表保守释放；不是堆指针就什么也不做 |
| `pa_rc_dec` | `(void*) -> void` | 引用 -1；归零时按 kind 表调 `dtor`，再按 kind/size 回对应 freelist 或 `free`（运行时内部走 `pa_rc_dec_fast` 内联） |
| `pa_rc_dec_slow` | `(void*) -> void` | 慢路径：统计、GC 期间只登记边、归零时 `rc_unlink` + 按 kind 表调 `dtor` + 回池/释放（untracked 对象跳过 `rc_unlink`；实例先按元数据调 `__del__`） |
| `pa_rc_temp` | `(void*) -> void` | 表达式临时值入栈，接管产生者的引用（不 inc；永生对象不入栈） |
| `pa_rc_temp_unknown` | `(i64) -> void` | unknown 值的入栈版本：查注册表确认是堆对象才入栈 |
| `pa_rc_temp_take` | `(void*) -> void` | 把临时栈上的新值取走，所有权转给槽/字段/返回值 |
| `pa_rc_mark` | `() -> i64` | 返回临时值栈当前水位（生成代码内联成一条 load） |
| `pa_rc_cleanup` | `(i64 mark) -> void` | 释放到指定水位；水位不变直接返回，越界 panic |
| `pa_rc_stats_init` | `() -> void` | 入口按 `PYADAMAS_RC_STATS` 打开统计，退出时打印 `[rc] ...` |
| `pa_rc_shutdown` | `() -> void` | 入口函数退出前把栈里残留的临时值逐个 `dec` 再释放栈存储（exact-RC 下残留的 untracked leaf 只能靠 RC 释放，直接 free 会永久泄漏） |
| `pa_register_literals` | `(void** objs, i64 n) -> void` | 把模块的静态字符串字面量登记进 RC 索引（只登记，不挂 GC 链） |
| `pa_static_strs_init` | `() -> void` | 填好 256 项驻留表 `pa_char_tab`；生成的 `main` 在序言里调，单字节字面量直接索引它 |
| `pa_closure_new` | `(i64 code, i64 n_caps) -> closure*` | 分配闭包负载并挂 cell 析构器 |

### 循环收集

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_gc_init` | `(void** roots, i64 n, void* stack_top) -> void` | 注册全局根表与栈顶，生成的 `main` 调一次；各读一次环境变量：`PYADAMAS_GC_STATS` / `PYADAMAS_GC_CONSERVATIVE` / `PYADAMAS_GC_INCR_MARK` / `PYADAMAS_GC_THREAD` / `PYADAMAS_GC_BGSTATS` / `PYADAMAS_GC_DISABLE`（`PYADAMAS_GC_TIMING` 是每轮收集时现读，不缓存） |
| `pa_gc_collect` | `() -> void` | 手动触发一次 major（gcbench 用）；常规触发在 `rc_alloc` 分配点：minor 阈值初始 2MB、major 初始 8MB，之后按 Go pacer / 老生代存活量自适应；大集合 major 的清扫由后续分配推进 |
| `pa_gc_unref_child` | `(void*) -> void` | 收集期 release 回调的子引用调整：`gc_phase` 非 0 时只调计数/登记边，否则按正常 `rc_dec` |
| `pa_gc_defer_free` | `(void*) -> void` | 增量标记期延后释放二级缓冲（标记线程可能正在读 `list->data` / `dict->entries`）；`GC_DEFER_CAP` 满了就立刻 `free` |
| `pa_gc_mark_active` | `() -> i32` | 后台标记线程是否在跑（`gc_incr_state == 1`）；容器还池前用它决定要不要走 `pa_gc_defer_free` |
| `pa_gc_write_barrier` | `(i64) -> void` | Dijkstra 插入屏障（0.330）：标记期把新值标灰；缓冲 4096 项，运行期只在 `gc_incr_state == 1` 生效。IR 发射由编译期 `PYADAMAS_GC_BARRIER=1` 门控，默认关 → 生成 asm 逐字不变 |
| `pa_gc_shutdown` | `() -> void` | 程序退出：先收尾在途增量收集，再按「整堆皆垃圾」sweep 交出出边、dec `gc_pend`、free 整条链，最后清各 freelist/缓冲池；untracked 对象不在链上，必须此前由 RC 归零（入口的 shutdown 顺序负责） |

### 字符串

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_str_concat` | `(str*, str*) -> str*` | 新建对象，两次 `memcpy` |
| `pa_str_repeat` | `(str*, i64) -> str*` | n 次重复；一次分配 + `memcpy`，负次数返回空串 |
| `pa_str_char_at` | `(str*, i64) -> str*` | 负索引先加 `pub`（码点数）；越界抛 IndexError；ASCII 返回驻留表单字节串（不分配），非 ASCII 现编 1–4 字节 |
| `pa_char_str` | `(i64) -> str*` | 按**字符编码**取 256 项驻留表（`c & 0xff`，不是数值）；0x00–0x7F 才是合法单字节串，其余槽位 `pub = 0` |
| `pa_str_from_i64` | `(i64) -> str*` | 手写十进制，不经过 `snprintf`；0..9 直接返回驻留的数字字符（`pa_char_str('0' + v)`，零分配） |
| `pa_str_any` | `(i64) -> str*` | unknown 值：堆字符串原样返回并补引用，否则按整数格式化 |
| `pa_str_from_f64` | `(double) -> str*` | CPython `repr` 规则，见下 |
| `pa_str_from_bool` | `(i64) -> str*` | 静态驻留的 `"True"` / `"False"` |
| `pa_str_from_none` | `() -> str*` | 静态驻留的 `"None"` |
| `pa_find_bytes` | `(const char*, i64, const char*, i64, i64) -> i64` | `memchr` 找首字节 + `memcmp` 校验；`find`/`count`/`replace`/`split`/`in` 共用 |
| `pa_str_eq` | `(str*, str*) -> i64` | 同一对象先命中（`a == b`）；再比长度、单字节/批量字节；返回 0/1 |
| `pa_str_cmp` | `(str*, str*) -> i64` | 三路比较，返回 -1/0/1；<=8 字节走内联循环，更长 `memcmp` |
| `pa_str_capwords` | `(str*) -> str*` | 单遍 `string.capwords`：按 ASCII 空白切词、词首大写/其余小写，只分配一个输出串 |
| `pa_percent_format` | `(str* pat, list* args, str* desc, i64 is_bytes) -> str*` | printf 风格 `%`；`desc` 每个字节描述实参域（`i` int、`b` bool、`f` float、`s` str/bytes、`n` None），非法组合抛 TypeError |

`pa_str_cmp` 用 `memcmp`，前提是 **UTF-8 的字节序与码点序一致**（这是 UTF-8 的设计性质），所以结果与 Python 的字符串比较相同。

### 哈希 / Base64

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_sha256_digest` | `(str*) -> str*` | SHA-256，返回 32 字节摘要（`bytes` 与 `str` 共用表示） |
| `pa_sha256_hex` | `(str*) -> str*` | SHA-256 小写十六进制，64 字符 |
| `pa_b64encode` | `(str*, i64 urlsafe) -> str*` | b64 编码；`urlsafe` 非 0 用 `-_` 字母表，不补 `=` |
| `pa_b64decode` | `(str*) -> str*` | 同时接受标准与 URL-safe 字母表；非法字符抛 `ValueError` |

### 输出

| 函数 | 签名 | 语义 |
|---|---|---|
| `pa_print_i64` | `(i64)` | `%lld` |
| `pa_print_f64` | `(double)` | 走 `format_double` |
| `pa_print_bool` | `(i64)` | `True` / `False` |
| `pa_print_str` | `(str*)` | 原样写出 `len` 个字节，不加换行 |
| `pa_print_none` | `()` | `None` |
| `pa_print_sep` | `()` | 一个空格 |
| `pa_print_end` | `()` | 一个换行 |

`print(sep=..., end=...)` 复用 `pa_print_str`——自定义分隔符就是「原样写一个字符串」，没必要单开函数。

### panic

| 函数 | 触发场景 | 输出 |
|---|---|---|
| `pa_panic` | 用户级 panic / 剩余内部错误 | 抛 `RuntimeError`；未捕获时 `pyadamas: uncaught ...` |
| `pa_panic_div0` | 整数除以 / 模以 0 | 抛 `ZeroDivisionError` |
| `pa_panic_overflow` | `INT64_MIN / -1` | 抛 `OverflowError` |

这些错误在有 handler 时可以被 `except` 捕获；没有 handler 时先经
`pa_print_traceback()` 打印函数级 `Traceback (most recent call last)`，再打印
`pyadamas: uncaught <type>: <message>` 并 `exit(1)`。0.494 起行号是抛出点真实行号
（此前一律 `line 0`）；帧数等于物理调用栈，`-O2` 内联会让帧数变少（逻辑帧未实现，
见 [compatibility.md](compatibility.md)）。它用 libgcc 的
`_Unwind_Backtrace` 逐帧取返回地址（0.163 起；0.160–0.162 是手走 rbp 链，
因此整个运行时都得 `-fno-omit-frame-pointer`），只有命中 codegen 注册的
PC → (函数, 行号) 表的帧才打印；没有表（旧产物/无调试信息）时只打印消息。
展开器靠 `.eh_frame`/`.eh_frame_hdr` 找 FDE，`link_program` 显式带
`-Wl,--eh-frame-hdr`。生成器/协程的堆帧不在调用栈上：`coro_step` /
`gen_run` / 异步生成器驱动在异常逃出时用 `pa_trace_attach` 把 resume 帧挂到
异常上，未捕获时追加打印（仅函数名，没有挂起行号）。内部不变量错误和 OOM
仍走 `panic_c` 直接退出，不打印回溯。

### 不走枚举的辅助函数

| 函数 | 调用方 | 说明 |
|---|---|---|
| `pa_debug_register` | 模块入口 | 注册 codegen 发出的 PC → (函数, 行号) 表 |
| `pa_print_traceback` | 未捕获异常路径 | 用 `_Unwind_Backtrace` 逐帧查表，打印函数级 `Traceback (most recent call last)` |
| `pa_trace_attach` | 生成器/协程异常逃出 | 把 resume 帧（函数名/行）挂到异常的 trace 链表 |
| `pa_trace_print` | 未捕获异常路径 | 追加打印协程/生成器逻辑帧 |
| `pa_pow_i64` | `gen_bin_int` 的 `Pow` | 快速幂；**负指数返回 0**（CPython 返回 float） |
| `pa_abs_i64` | `abs(int)` | 整数绝对值，回绕语义 |
| `pa_str_eq` / `pa_str_cmp` | `gen_cmp` | 参数形态固定，没必要进枚举 |
| `pa_static_strs_init` | 生成的 `main` 序言 / 模块 init | 填好 `pa_char_tab` 与 `"True"/"False"/"None"` 驻留对象；必须晚于索引开关（驻留对象要不要登记进 RC 索引取决于它） |
| `floor` / `fmod` / `pow` | libm | 浮点 `//`、`%`、`**` 直接用 libm |

## 浮点转字符串

`format_double` 是运行时里最长的一段，规矩跟 CPython 的 `repr` 一致：

1. 从精度 1 往上试，找**最短的、能 `strtod` 读回原值**的数字串。
2. 按小数点位置决定排版：`decpt` 在 `-4 < decpt <= 16` 用定点，否则科学计数法（指数至少两位、带符号）。
3. 整数值补 `.0`。

两个反例说明为什么不能偷懒：

- 直接用 `%g`：`%g` 是「指数 ≥ 精度」就切科学计数法，而最短数字串精度常常只有一两位，于是 `10.0` 被排成 `1e+01`。
- 精度从 17 往下找：会停在「第一个失败的精度之上」，多吐末位数字（`-84.992391262976952` 而不是 `-84.99239126297695`）。

## 内存模型

**引用计数。** 每个堆对象（字符串、列表、元组、字典、集合、类实例、闭包……）带隐藏的 32 字节
`PyAdamasRc` 头（0.695 起；字段见「对象布局」）；所有权约定：

- 槽 / 全局 / 字段 / kind 1 列表元素持有引用；
- `load` / `field.get` / `list.get` 只借用，不增加计数；
- 函数形参在入口统一 retain 一份，出口释放；
- 返回值在返回处 retain，调用方拿到的是新引用；
- 每个新堆值带着 `rc=1` 进临时值栈，语句 / 循环 / 函数边界按 mark 清理。
- **新值移动**：刚产生、还没被别名的堆值写入槽 / 全局 / 字段 / 容器元素，
  或直接作为返回值时，降级器用 `pa_rc_temp_take` 把临时栈上的引用直接转给
  目标，省掉「retain 一次、cleanup 再 dec 一次」；写入后被别名或再次读取时
  不再移动，按普通 retain 处理。`list` / `tuple` / `dict` / `set` 字面量与
  推导式在构造成功后同样转移元素引用。

临时值栈让降级器不用做活跃性分析：就算某个分支、`continue`、`break`
跳过一条清理路径，下一层边界也会兜底。代价是纯堆操作会多几条指令
（mark/cleanup/inc/dec 的快路径都已内联，见「引用计数」）；完全不含临时
堆值的语句、循环和函数会把 mark/cleanup 在降级期删掉，所以整数代码的
生成结果与 0.6.1 完全相同。

引用计数处理不了两类东西：**环**和**类型看不见的引用**。它们交给下面的
循环收集器：

- 对象自环、相互递归闭包形成的 cell 环：分配量超过新生代阈值（初始 2MB）
  触发 minor（trial-deletion），超过 major 阈值（初始 8MB，随后按老生代存活
  量自适应）触发 major（标记-清扫）；进程退出时也会清空整个堆。
- `unknown` 容器元素、unknown 字段/全局：写入时用 `pa_rc_inc_unknown`
  （或已知堆类型时 `pa_rc_inc`）持有，覆盖/销毁时用 `pa_rc_dec_unknown`
  释放。注册表先确认机器字确实指向堆对象，因此整数和静态字面量都不会
  被误减；容器 kind 2、`field_heap == 2`、全局的 `maybe_unknown` 都走
  这条路径。剩余不精确的地方是 unknown 类型的**局部槽**：它们是借来的引用，
  不计入 rc，靠帧记录的地址 + 临时区位图保守扫；表达式临时值由 `pa_rc_temp_unknown`
  持有并释放，不是缺口。
- 注册表维护一份开放寻址索引（墓碑复用、按存活数决定扩容或原地压缩），
  索引本身只随存活对象数增长。exact-RC 模式（编译器证明整程序没有 unknown）
  下入口调 `pa_disable_unknown_index` 关掉索引；`pa_set_index_readonly` 是只读模式
  （索引不维护、查询恒失败，但允许 unknown 走容器位图/帧记录这些不依赖索引的路径）。
- **析构时机**：有 `__del__`（0.539）——RC 归零、调 dtor 之前经元数据 dunder 表调一次；
  `__del__` 里再触发另一个对象的析构时那一层的 `__del__` 会跳过（防重入）。GC 环清扫
  （`gc_free_body`）**不跑用户代码**，所以环里的 `__del__` 不会执行（与 CPython 的差异）。
  目标复活后保留已有弱引用；GC 清扫时在释放本体之前使指向垃圾对象的弱引用失效。
  GC 默认是单线程分代收集；`PYADAMAS_GC_INCR_MARK` / `PYADAMAS_GC_THREAD`
  可开增量标记与后台标记线程（opt-in，默认关，见「循环收集器」）。major 的**清扫**按
  集合规模分片（>= 20000 个对象时摊到后续 `rc_alloc`）；默认路径**标记仍同步做完**。

静态类型的好处是 RC 插桩位置是确定的：赋值、传参、返回、容器写入都是
明确的增减引用点。GC 只是兜底，不替代 RC。

**异常路径**：跳过普通函数帧时不执行 `release_slots`，两种展开机制各有一套：

- setjmp 路径：`exc_longjmp` 先 `pa_frame_unwind(handler_top->frame)` 按帧记录逐槽释放并清零；
- 表驱动路径：personality 在 phase 2 的 handler 帧里调 `pa_frame_unwind_to_cfa`（方案 G），语义相同。

槽地址最低两位是标志：bit0 表示「可能非堆」（走 `pa_rc_dec_unknown`），bit1 表示「只给 GC 扫描的
借来引用」（异常展开跳过，不释放）。帧记录同时是 GC 的影子根表（头 6 字：`prev`/`n`/`scan_base`/
`scan_words`/`scan_mask`/`cfa` + 槽地址数组）。handler 记录的 `mark` 水位由 landing pad 的
`RcCleanup` 精确清掉；生成器/协程的槽在堆帧里，由帧的 gcrel 释放。

## 循环收集器

引用计数会立刻释放不成环的垃圾，所以收集器只需要处理环。**分代**：上次收集后分配、
还没晋升的对象在新生代（`young_buf`，下标存 `young_idx`），其余存活对象是老生代（`old_bytes` 记账）。
`gc_ready == 0`（`PYADAMAS_GC_DISABLE=1` 或未初始化）时循环收集整体关闭，只靠 RC（会漏环）。

**触发**（`runtime/rt_core.c` 的 `rc_alloc` 分配点）：

- minor：`alloc_since_gc >= young_threshold`（初始 2MB，即 `PYADAMAS_GC_THRESHOLD`）；之后按 Go pacer 公式
  重算 `Target = Live + (Live + roots)`（GOGC=100，`roots` = 临时栈字数），下限 2MB；
- major：`alloc_since_major >= major_threshold`（初始 4×2MB = 8MB，之后 `old_bytes*2`，下限 8MB）。
  连续两轮、三轮零回收的 major 分别将倍数从 2 提至 4、8（封顶），有回收就复位；下限仍为 8 MiB。

**minor（trial-deletion）**：集合 = 新生代。

1. `gc_phase = TRIAL`：对集合内每个对象跑 `release`，把每条出边从子对象 `rc` 试减；
2. 减完 `rc > 0` 的对象被集合外引用，是根——老对象/全局/临时栈/堆槽的引用都在真实 `rc` 里，
   不需要写屏障；再沿出边标记。unknown 局部槽这类「借来的」引用不计入 `rc`，由帧记录登记的
   地址 + 临时区位图 + `_setjmp` 存下的 callee-saved 寄存器兜底；exact-RC 模式直接跳过扫栈；
3. `gc_phase = RESTORE`：标记对象再跑一遍 `release` 把出边计数加回，并晋升为老生代；
4. 清扫：垃圾对象先跑 `release`，把指向老对象的边攒进 `gc_pend`，本轮对象释放完再按正常 RC 处理这些边。

**major（标记-清扫）**：集合 = 整堆（`heap_head` 链；IMMORTAL 对象在装配后显式标活，因为它们可能只被
C 静态变量持有、不在任何根里）。根包括全局根表、活动/保存/展开中的异常值及载荷、临时值栈、帧记录、
寄存器、停驻 worker 和挂起的 vthread。所有 major 在释放首个对象前统一交还垃圾指向存活对象和叶子的引用。
**默认路径标记一次同步做完**（`gc_drain`），只把本体清扫按集合
规模分片：集合 < `GC_INCR_MIN_SET`（20000）时直接同步清扫完（小集合分片反而更慢，打断分配路径缓存局部性）；
大集合只启动 `gc_incr_state = 2`，真实清扫由后续每次 `rc_alloc` 按 `GC_SWEEP_BUDGET = 512` 推进，
两次推进之间隔 `GC_INCR_STRIDE = 16` 次分配。分片期间 `gc_phase` 非 0：`pa_rc_dec` 只调计数或登记 `gc_pend`，
不重入释放（否则清扫中重入释放会撞上队列里的指针）。地址表按「本轮集合」建，minor 时只有新生代那么大。

**增量标记（阶段 1，opt-in）**：`PYADAMAS_GC_INCR_MARK=1` 时 major 走「根扫描一次拍快照 →
`gc_incr_state=1` 分片标记（`GC_MARK_BUDGET = 64`）→ 排空后同步清扫 → `gc_incr_finish`」，配合：

- **Yuasa 删除屏障（shade-on-delete）**：`gc_phase == GC_PHASE_INCR_MARK` 时 RC dec 归零的对象不立即 free，
  先标灰进标记队列、置 `DEFER` 位并登记 `gc_pend`，本轮收尾统一释放（修掉 13_gc 那类 UAF 与 174 的漏释放）；
- **Dijkstra 插入屏障**：`pa_gc_write_barrier`（缓冲 4096 项）把标记期写入的新值标灰，运行期只在 `gc_incr_state==1`
  生效。**IR 发射是编译期门控** `PYADAMAS_GC_BARRIER=1`（旧 C++ 实现 `cpp-final:src/lower/impl_rc.h` 的 `gc_barrier`；原生自举树当前未实现该门控，运行期入口 `pa_gc_write_barrier` 保留），**默认关 →
  生成 asm 逐字不变（26 热基准按构造保护）**；当前只在**实例字段写**发射（容器/槽写路径未接，阶段 1 仍是原型）。
- **mark assist**：`gc_incr_step` 挂在分配点、每次有界预算，把长停顿摊成小步（同线程，不占另一个核）。

阶段 1 的验收记录里，开启后吞吐有明显回退（−32%~−52%，见 [concurrent-cycle-gc-design.md](concurrent-cycle-gc-design.md) §8.2）；原型不追性能，所以保持 opt-in、默认关。
默认关时行为/asm/leak 与同步标记逐字一致。

**后台标记线程（阶段 2，opt-in，默认关）**：同时设 `PYADAMAS_GC_INCR_MARK=1` 和 `PYADAMAS_GC_THREAD=1` 才起。
一个 detached pthread 从共享工作栈 / 线程私有 LIFO（`__thread`，4096 项）取对象扫描；mutator 侧保留根扫描与
mark-termination（排空屏障缓冲 + 清扫 + `gc_incr_finish`）。标记期 mutator 会还池/释放二级缓冲
（`list->data`、dict 的 `entries`/`order`），线程可能正在读，所以这些 free 走 `pa_gc_defer_free`
（`GC_DEFER_CAP = 4096` 的待释放链，termination 时统一 free；修之前 8 次跑 5 次崩，修后 20/20 稳定）。
**实测（gcbench）：同步标记 0.170s → 增量+后台线程 0.210s，墙钟慢约 24%，默认关。**
归因（[concurrent-cycle-gc-design.md](concurrent-cycle-gc-design.md) §9.3–9.4）：不是线程创建（spawn 20 次共 0.76ms）、
不是工作栈原子操作（私有栈 0 改善）、也不是 false sharing；是 `gc_mark` 的哈希查表 + 保守扫描——
unknown 域没有精确类型，任何机器字都要按「可能是指针」走不 dereference 的路径。这是设计差异不是技巧问题；
要降只能提升 unknown 域类型精度（编译器侧）或接受并发标记的固有吞吐成本。

**不在链上的对象不参与收集。** `rc_alloc_untracked` 分出去的对象（全非堆元组；exact-RC 模式下连
字符串 / range / struct 这类叶子也走这条）不进 GC 堆链、也不参与收集，只由 RC 归零时 `dtor` 释放。
这条捷径的正确性来自一个不变量：**untracked 对象没有任何出边（或出边只指向同样 untracked 的叶子），
因此不可能参与引用环**。`LEAF`（`rc_alloc_leaf`）是第三种：保留 `rc_index` 成员资格但不进堆链/新生代
（`dict[str, 标量]` 这类出边全是叶子/标量的对象），形状变化时用 `pa_rc_track` 重新入链。

收集现场用全局 `gc_phase` 把 `pa_rc_dec` 分流：trial/restore 只调整集合内对象的计数，清扫把集合外的边
登记到 pending，都不在 GC 内部触发释放。生成器帧的槽释放走 `pa_gen_slot_release`，只有非 trial/restore
阶段才清零槽（trial/restore 不能破坏生成器状态）。

保守扫描的代价是「误报只会延迟回收」：登记区或寄存器里的整数如果恰好等于某个堆地址，会把它当根留下；
不会把可达对象误判成垃圾。误报面已经从「整段真实栈」缩小到「登记过的 unknown 槽 + 可能装指针的帧的临时区」，
纯类型化帧不参与扫描；临时区里「不可能装指针的字」也不再扫（见下一节）。

**退出**：`pa_gc_shutdown` 先 `gc_incr_finish` 收尾在途增量收集（否则 `gc_pend` 与堆链顺序会 UAF），
再按「整堆皆垃圾」的 sweep 口径交出出边、dec `gc_pend`、free 整条链，最后清字符串/列表/dict/float 盒
freelist 与 dict 缓冲池（否则 LeakSanitizer 会把这些纯缓存报成 Direct leak）。

### GC 诊断与临时区扫描收窄

**诊断开关**：`PYADAMAS_GC_STATS=1` 打开 GC 诊断。入口 `pa_gc_init` 只读
一次环境变量、缓存成全局 int，之后分配 / RC 热路径没有任何额外读写；关闭
时 GC 仍走原来的单遍扫描路径。每轮收集完成时往 stderr 打三行，退出时打汇总。
`total_ms` 包含发起和各次推进的时间，不含分片之间的应用执行时间；`incremental_ms` 是其中分片推进的部分，不能重复相加。
`max_ms` 是单轮累计工作时间的最大值，不是最大单次停顿；不计算独立后台线程的 CPU 时间。
同一入口还读 `PYADAMAS_GC_INCR_MARK` / `PYADAMAS_GC_THREAD` / `PYADAMAS_GC_BGSTATS` /
`PYADAMAS_GC_DISABLE`；`PYADAMAS_GC_TIMING=1` 是每轮 `gc_collect` 现读，打印分段耗时。

```
[gcstats] #3 minor 0.412ms set=1200 freed=1190 live_objs=2345 live_bytes=456789
[gcstats]   roots frames=4 slots=7 temp_words=12/40 reg_words=25 mask=on
[gcstats]   cons_kept 3 objs / 240 bytes (temp=2/160 slot=1/80 reg=0/0)
```

- `set` / `freed` / `live_objs` / `live_bytes`：本轮集合大小、清扫掉的对象
  数、收集后链上存活对象数与堆字节数；
- `roots`：登记帧数、登记槽数、临时区实际扫描字数 / 整段字数、寄存器扫描
  字数（`setjmp` 存下的 callee-saved 寄存器，按机器字整段扫）、位图是否
  生效（`on` / `none` / `off(conservative)`）；
- `cons_kept`：**没有精确根能到达、只在保守扫描阶段才被标活的对象**。诊断
  模式下，同步标记先把全局、临时栈、已知堆槽这些精确根扫完并排空工作栈，再扫临时区 /
  unknown 槽 / 寄存器；第二段新标上的对象就是「只靠保守根维持」的那批——
  按首次发现的根归因，包含真实借用，不能直接当成垃圾量。增量标记的 major 不做分段归因，
  避免诊断提前排空标记栈；该模式的零值不表示没有保守根。

**临时区扫描收窄**：`PyAdamasFrame` 的头是 **6 个字**（`prev`/`n`/`scan_base`/`scan_words`/
`scan_mask`/`cfa`），槽地址数组从第 7 个字起。`scan_mask` 是临时区位图：bit i = 1 表示第 i 个字
可能装指针；NULL 表示整段扫描。生成代码按 vreg 的静态类型算位图：

- 只有「证明可能装指针」的字才置 1：`unknown` / 无类型，以及
  `Optional[unknown]`、`BoundMethod`、非 C 结构体指针（有指针机器表示但
  静态上说不清谁持有）；一个 vreg 槽被多个 vreg 复用时按字取并集。
- 没有这样的字时 `scan_words = 0`：这一帧的临时区完全跳过（纯
  int/float/bool 帧、只含已类型化堆引用的帧）。
- int / bool / float / None / Optional[标量] 的机器表示不可能是堆指针，不
  置位；类型化堆引用（str/list/dict/类实例……）也不置位——它们要么是 owned
  （临时栈 / 槽 / 容器持有，GC 从精确根可达），要么是 borrowed 而持有者
  本身从根可达。这条前提本来就是「纯类型化帧整帧不扫」的既有依据，收窄
  只是把它用到含 unknown 的帧上。
- 兜底：收窄不到一半时不发位图、做回整段扫（每字判断的成本反而更贵）；
  vreg 槽号与 vreg 表对不上时回整段；生成器 / 协程帧不参与（槽在堆帧里，
  不走帧记录）；名字槽仍按精确地址登记，不受位图影响。
  `PYADAMAS_GC_CONSERVATIVE=1` 时忽略位图，完全退回整段保守扫描——回归
  验证和线上回退都用它。

收窄只删「临时区里不可能装指针的字」，从不删已登记的槽和寄存器扫描；方向
永远是多扫而不是少扫：少扫一个真正含指针的字就是提前释放（UAF），比多留
一个垃圾严重得多。

**实测口径**：收窄的原始数据（0.175，2026-11-16，Debug 构建 + `PYADAMAS_GC_STATS=1`，当时 `tests/run` 163 个用例、143 轮收集）是：
临时区扫描字数合计 **2901 → 403 字（13.9%）**、全量「只靠保守根保留」合计 **92 个 / 8144 字节 → 0**；
两个误报用例（`151_gc_generations.py` 6 个 / 576 字节、`160_gc_scan_narrow.py` 86 个 / 7568 字节）收窄后都归零，
输出与 CPython 逐字节一致。这些是 0.175 的数字，**不是当前规模**；当前验收口径见 CHANGELOG 0.71x–0.72x 的套件记录
（602 ran ok / 0 失败、全量 ASan 602 rc=0），这一分项没有在产品构建上重测。

收窄只删「临时区里不可能装指针的字」，从不删已登记的槽和寄存器扫描；方向永远是多扫而不是少扫：
少扫一个真正含指针的字就是提前释放（UAF），比多留一个垃圾严重得多。

验证命令（用独立的 Debug 构建目录即可；正式构建口径见 AGENTS.md §2，下面以 `build/gc` 为例）：

```bash
cmake -S . -B build/gc -G Ninja -DCMAKE_BUILD_TYPE=Debug
cmake --build build/gc -j4
PYADAMAS_TEST_JOBS=4 bash tests/run_tests.sh build/gc build/gc/pyadamas
PYADAMAS_GC_CONSERVATIVE=1 PYADAMAS_TEST_JOBS=4 \
    bash tests/run_tests.sh build/gc build/gc/pyadamas
./build/gc/pyadamas build -o /tmp/stress stress.py
python3 -c 'import resource,subprocess
def lim(): resource.setrlimit(resource.RLIMIT_AS,(16<<20,16<<20))
p=subprocess.run(["/tmp/stress"],preexec_fn=lim)
print(p.returncode, resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)'
```

注意 `PyAdamasFrame` 的头现在**6 个字**（`prev`/`n`/`scan_base`/`scan_words`/`scan_mask`/`cfa`）：
改帧记录布局必须同步 `runtime/rt_internal.h` 与 `src/backend`（`rec_off` / `rec_words`），
并且运行时和生成代码一起重编。

## 加一个运行时函数

1. 降级侧用 `src/lower/ir.py` 的 `e_call_rt`（有返回值）或 `e_call_rt_void` 生成 `call.rt <符号名>(...)`；标量与指针都按机器字传递，浮点按 `double`。
2. 后端 `src/backend/emit.py` 的通用 `call.rt` 路径按目标 ABI 装填实参并写回结果。需要特殊寄存器或内联快路径时，在 `emit.py` / `asm.py` 的对应分派处加分支；若新符号返回借用值，同步检查 `src/lower/borrow.py` 的借用分类。
3. `runtime/rt_*.c`（先看 `runtime/rt_internal.h` 选文件）：实现，函数名与 IR 里的名字一致，参数用 `int64_t` / `double`（指针按 `int64_t`）。可恢复错误抛异常（`pa_raise_c`），内部不变量/OOM 走 `panic_c`。
4. `docs/runtime.md`：函数表加一行（可选；权威实现是 `runtime/rt_*.c`）。

参数超过 3 个、或者要传浮点时，先确认目标的实参寄存器数量与位置（见 `src/backend/abi.py` 的 `TargetABI`），再照抄相邻的调用点。

## 未来

- **异常语义补齐（不是机制，是语义）**：展开机制（表驱动 + setjmp 降级路径）已经定型；缺的是 CPython 语义：
  隐式 `__context__`、`e.__traceback__` 属性、`args` 保留原值而不是字符串化。要补这些，得先把异常对象从
  「malloc 的扁平 `{type,message,cause,trace,...}`」升级成正常的语义对象（或至少把 args 改成 RC 列表的通用值）；
  traceback 链（`phys`/`phys_extra` + kind `OBJ_TB`）已经在，见「异常」的已知缺口。
- **更精确的根**：帧记录已经把 unknown 槽的扫描收窄到登记地址，临时区也按静态类型位图收窄（见「GC 诊断与
  临时区扫描收窄」）。剩下的空间是活跃性：位图按「字」收、不按「时刻」收，不活跃的 unknown 字仍会被扫，
  需要栈映射 / 活跃性分析。增量**标记**（阶段 1）已 opt-in 落地、后台标记线程（阶段 2）也已跑通但默认关
  （墙钟 +24%）；要真并发还得把标记期所有释放都纳入灰对象协议，并提升 unknown 域类型精度——
  结论与后续顺序见 [concurrent-cycle-gc-design.md](concurrent-cycle-gc-design.md) §9.4–9.5。
- **unknown 局部槽**：容器元素、字段和全局已经用 RC 索引精确释放（`pa_rc_dec_unknown`），表达式临时值
  也由 `pa_rc_temp_unknown` 持有并释放；只有 unknown 类型的局部槽仍是借来的引用（不计入 rc），靠保守扫栈
  兜底。彻底解决需要给值加运行时标签，或者把 unknown 从语言里消掉。

> 0.271–0.300 的逐条运行时改动（dict 缓冲池化、`pa_dict_try_get`、单次 mix64、`pa_rc_temp_take` 永生早退、str 下标 ASCII 快路径等）已逐字归档 → [archive/runtime-0.271-0.300-addendum.md](archive/runtime-0.271-0.300-addendum.md)。
