# 15 · 值表示与数据布局

> 工作树含未提交改动，以磁盘为准；本轮只读、未重跑基准，数字引自 `docs/opt-explore/BRIEF.md:22-66`。

## 0. 汇总卡片

- **一句话根因**：静态 `int/float/list` 已多用 8B 原始槽和 `f64` 寄存器；主要成本是 `buffer` 索引走运行时 ABI、窄元素宽度未真正紧凑存储、用户类为 32B RC 头加全 8B 字段的 AoS，以及动态/Optional/容器别名的转换、位图和闭包 cell 间接。
- **最大单点收益（估算未实测）**：G13 `7901.5ms → 约1300–2600ms`（约 3–6 倍，难度 **M**）；C3 内存压缩空间大，但需 profile，不能承诺 2 倍。
- **可借鉴模式（4）**：平坦类型数组/SoA（Arrow、NumPy）；标量特化容器与共享 cell（Rust、Swift）；NaN-box/低位 tag（LuaJIT、OCaml/GHC）；紧凑头/值内联（Lilliput、Valhalla）。
- **优先级**：P0 直接寻址 buffer、补窄 dtype、A2 汇编归因；P1 typed cell、最终类 SoA/专用数组、稠密标量 dict；P2 NaN-box、紧凑 RC 头、f32 容器和指针压缩。

## 1. 结论摘要

1. 不是统一 `PyObject*`：静态 `int/bool` 是原始机器字，`float` 是 `f64`；`list[int]`、`list[float]` 数据槽均为 8B，靠 `elem_kind=0/4` 区分。未知域、溢出整数、动态浮点和部分 Optional 才 box/tag（`runtime/rt_api_layout.h:28-30,149-199`；`docs/reference/dynamic-representation.md:12-30,98-105`）。
2. A2 的 12.8 分不能归因于每轮装箱。累加器是静态 `float`，O2 有 FP 槽、call mask 和 `sqrtsd` 快路径；是否仍有转换、调用或栈溢出需汇编证实（`bench/.../pya/main.py:63-74`；`src/backend/o2_fpslot.py:28-47`；`src/backend/emit.py:625-658`）。
3. G13 的 `buffer_i32` 每次读写都可能进入 `pa_buffer_get/set_i64`，再做 magic、边界、kind 和宽度转换；邻接 `list[int]` 反有内联寻址。C3 的 `ANode` 是 64B AoS 且带 RC/list 指针流量；G3 的 int 键值未装箱，成本更可能在 hash/probe/tombstone/独立索引；B2 主要是 bytes 哈希、双查和字典元数据。
4. 新表示不能原地破坏边界：int→float、动态别名、Optional float、嵌套容器、闭包共享捕获均需校验、复制、RC 或形状升级（`docs/reference/container-boundary.md:39-50,114-123`；`src/lower/promote.py:6-14,302-337`）。

## 2. 现状与证据

RC 头 32B：`next/prev` 共 16B，`rc@16`、`size@20`、`kind@24`，GC/young 标志在 25–31；`0x80000000` 为 immortal。`rc_alloc` 记录载荷大小，实际另加头；GC 会计也加 32B（`rt_api_layout.h:205-220,247-248`；`bootstrap/runtime_selfhost_core_finish.c:2277-2316,2362-2384`）。`src/shared/runtime_layout.py:20-41` 固化同组偏移；`src/backend/o2_layout.py:620` 是基本块布局，不是对象字段布局。

| 值 | 布局与名义大小 | 证据 |
|---|---|---|
| int/bool/float | 普通 int、bool 静态为 8B 原始值；BigInt 为 RC32+`8+4n`；动态 float 盒为 RC32+8B，`kind=8`；`list[float]` 为 f64 位模式，`kind=4` 且不逐元素 RC。Optional 浮点保留 None/float 盒；`int|None` 是原始 i64 加 None 单例。 | `rt_api_layout.h:28-30,52-62,149-162`；`runtime/selfhost/bigint_mod.py:41-45`；`list_core_mod.py:128-195,380-395`；`dynamic-representation.md:16-30,98-105` |
| str/bytes | 载荷 32B：`pub@0`、`len@8`、`chash@16`、`data@24`，外再加 RC32；≤15B 串可复用头前 16B，长串在载荷后追加。bytes 同结构、`kind=STR`，以 `pub` 存字节数。 | `rt_api_layout.h:13-20,144`；`runtime_selfhost_core_finish.c:2403-2445`；`runtime_layout.py:29-33` |
| list/tuple | RC32+`PyAdamasList`48B：`len/cap/data/elem_kind/heap_bits/bits_cap`；数据 8B/槽，8 槽内联块约 144B。kind：0 非堆、1 堆、2 未知/混合、3 空、4 f64、5 str 向量。tuple 复用 list 结构。 | `rt_api_layout.h:28-50`；`src/backend/func.py:55-112`；`runtime/rt_rc.c:254-264`；`docs/design/runtime.md:111-145` |
| dict/set | 按当前字段 dict 载荷 **120B**（旧文档写 112B，漏了 `version/default_factory`）；条目 **32B**：`hash/key/val` 各 8B、`prev/next` 各 4B；另有 i32 index/order。int/bool 键 `key_kind=0/key_own=0`，str=1、float=2；堆值有 own 标记。set 复用 dict。 | `rt_api_layout.h:85-127`；`src/lower/promote.py:84-98,204-212` |
| class/struct | 类实例 RC32+`vtable@0`+字段 `@8+8i`，动态属性时尾部再加 dict；3 字段 ANode 名义 64B。字段按类型决定堆/RC；unknown 写需 retain/旧值 release。C struct 可含 i8/i16/i32/f32 等紧凑宽度并整体拷贝；用户类字段仍按 8B 槽分配。 | `func.py:216-226,228-310`；`src/backend/data.py:364-382`；`src/lower/container_inference.py:107-127`；`src/backend/mod.py:98-101,469-528`；`docs/design/runtime.md:213-248` |
| closure/buffer | 闭包 RC32+`code@0,n_caps@8,cell@16+8i`；cell 是单元素 list，单捕获的 4 槽 list 约 112B，闭包约 56B。buffer 为 RC32+32B `magic/data/len/kind`，数据单独分配；运行时宽度仅见 kind0=8B、kind1/2=4B，`i8/i16/u16/f64` 等构造名未见独立宽度分支，若没有其它改写会落到 8B。 | `rt_api_layout.h:153`；`src/lower/closure.py:330-383`；`runtime/selfhost/buffer_mod.py:18-21,106-118,160-215`；`src/lower/call_b.py:690-723` |

基准对应：A1/A2 见 `main.py:40-74`，A2 每轮 `float(i)`、`sqrt`、除法和进位，静态浮点槽不能证明无溢出到栈。G13 用 `buffer_i32` 与多个 `list[int]` 邻接索引（`main.py:1419-1479`）；int list O2 快路径见 `o2_idx.py:457-525`，但仍有边界和慢路径。C3 分配 1200 万个三字段节点（`main.py:610-633`）；G3 为 int 键值的插入/查询/删除（`main.py:1330-1351`）；B2 是短 bytes 键、双次 dict 访问和计数更新（`main.py:283-311`）。GC 扫描依赖对象 `kind/size` 与链表（`runtime/rt_gc.c:745-779`）。

## 3. 根因排序

1. **buffer ABI 与宽度契约（中高置信）**：逐元素调用、magic/边界/kind 分支和符号扩展会压过 4B 数据访问；窄类型若按 8B 存储还会损失缓存密度。G13/A8 最可能验证。
2. **RC/AoS/容器元数据流量（中置信）**：C3 的 64B 节点、list 指针数组、容量增长和 RC；闭包额外 cell 头/位图/间接；G3 的 32B 条目、index/order、tombstone 和 probe。G3 不是键装箱问题。
3. **动态边界保守转换（高置信，但未必命中单态热点）**：混合 list 升级 kind2、heap bitmap、`rc_track`、int→float 复制、Optional float box 和 dict 形状变更。G13/G3 已静态特化，不能把这些成本当作其主因。
4. **数值代码生成（待证）**：A2 需检查 FP 寄存器、调用、转换、除法/平方根和循环不变量；当前不能给装箱结论。

## 4. 现代模式

1. **平坦类型数组/SoA（Arrow、NumPy）**：连续紧凑 dtype 与无对象头的列存储；C3 可拆为多组 i64 数组，G13 直接用 4B 网格。`https://arrow.apache.org/docs/format/Columnar.html`、`https://numpy.org/doc/stable/user/basics.types.html`。
2. **标量特化容器/共享 cell（Rust、Swift）**：瘦 `Vec` 三元组、小型向量内联；闭包用专门可变 cell 而非完整 list。`https://doc.rust-lang.org/std/vec/struct.Vec.html`、`https://docs.rs/smallvec/latest/smallvec/`、`https://github.com/swiftlang/swift/blob/main/docs/ABI/ValueWitness.rst`。
3. **NaN-box/低位 tag（LuaJIT、OCaml/GHC）**：一个字编码 double、整数、短指针和 tag；现有 `PA_TAG_*` 尚未形成完整 NaN payload 方案。AOT 下应做成离线可验证开关。`https://luajit.org/faq.html`、`https://v2.ocaml.org/manual/runtime.html#s:representation`。
4. **紧凑头/值内联（Lilliput、Valhalla）**：8B 头、值类和内联数组可降低分配密度；但 PyAdamas 的 GC、RC、vtable、生成汇编和偏移都依赖现状，属长期 P2。`https://openjdk.org/projects/lilliput/`、`https://openjdk.org/projects/valhalla/`。

## 5. 落地方案

| 方案 | 文件/函数 | 难度与风险 | 契约、迁移和估算 |
|---|---|---|---|
| P0 buffer 直接寻址 | `expr_gen.py`、`call_b.py`、`o2_idx.py`、`o2_vec*.py`；保留 `pa_buffer_*` 慢路径 | **M**；须保负索引、越界、异常、别名和索引溢出语义。 | 不改对象头；循环外做 data/len/kind 不变量，连续/只读/单向写先落地。未知 buffer 仍走运行时检查。G13 假设 `7901.5→1300–2600ms`，未实测。 |
| P0 窄 dtype 落实或显式拒绝 | `buffer_mod.py`、`call_b.py`、类型检查宽度消费处、测试 | **S–M**；核对 FFI、bytes 转换、切片和溢出。 | 新 dtype 与 list kind 分离；跨动态边界转换，不按位解释。若 i8 等确实误按 8B 分配，A8 缓存密度理论可提升 4–8 倍，仍需实测。 |
| P0 A2 汇编归因 | `o2_fpslot.py`、`o2_fpwin.py`、`o2.py`、`o2a.py` | **S** 归因、**M** 修复；注意 Win64 ABI 和异常槽。 | 不改值表示。只有证明 spill/call/转换主导后再改；当前不给虚假目标。 |
| P1 typed cell | `closure.py`、`closure_mod.py`、`rt_api_layout.h`、`rt_rc.c`、`rt_gc.c` | **M–L**；共享捕获、生成器、异常、GC 位图和动态逃逸都要覆盖。 | 新 cell kind 或尾部标量+位图；若 cell 可能进入 `unknown` 或动态容器，保留 list cell/转换。单捕获名义分配有望从约 168B 降至 56–88B 量级。 |
| P1 最终类 SoA/专用数组 | 类/容器推断、`func.py`、`container_inference.py`、新数组运行时 | **L**；对象身份、字段地址、继承、动态属性、GC 屏障和序列化可能依赖 AoS。 | 仅用于无堆字段、无动态属性、无虚分派逃逸且无动态别名的最终类；否则复制、包装或回退。C3 载荷理论可由 64B 降到 24B，保守估算 `2095→1200–1800ms`，非 2 倍结论。 |
| P1 稠密 int dict | `dict_mod.py`、`promote.py`、`rt_dict_layout.h`、`rt_gc.c` | **M–L**；顺序、tombstone、迭代、defaultdict、子类和形状升级。 | 纯 int 键且无顺序需求时启用紧凑索引/删除复用；出现 str/float/object 或别名写入时升级元数据或复制。G3 布局单项估计仅约 1.1–1.5 倍，需 perf 确认 probe 成本。 |
| P2 NaN-box/f32/紧凑头 | `rt_api_values.h`、`rt_api_layout.h`、`any_num_cmp_mod.py`、`list_core_mod.py`、`dict_mod.py`、`promote.py`、GC 和全部硬编码偏移 | **L**；影响 RC、GC、容器所有权、FFI、调试和异常。 | `int|None` 可继续 raw+None；`float|None` 才评估 NaN 编码；`list[f32]` 必须有独立 kind 和复制转换。紧凑头/指针压缩需全量偏移适配，不宜与容器改造同批。 |

容器红线：`int` 与 `float` 位模式不能互读，`promote_list_i2f` 逐元素转换（`promote.py:302-337`）；D→S list/dict 是写前逐元素/递归校验，合法值可共享，不兼容则失败（`container-boundary.md:39-47`）。新 dtype、SoA、cell、NaN tag 都要有独立标识、动态写入转换、RC/GC 位图和 COW/形状升级；嵌套容器、`extend`、切片、dict 合并和异常回滚复用既有所有权协议。

## 6. 验证与度量

在 `docs/opt-explore/scripts/15/` 放几十行探针，覆盖 i32/u8/f32、负索引与越界、buffer 别名、int→float、Optional float、闭包共享 cell、动态 list/dict 升级；单次 <2s。构建命令：

```powershell
$env:PYADAMAS_STDLIB_DIR='D:\code\py\PyAdamas\stdlib'
& 'D:\code\py\PyAdamas\build\win\pyadamas.exe' build -O2 `
  -o 'D:\code\py\PyAdamas\docs\opt-explore\scripts\15\probe.exe' `
  'D:\code\py\PyAdamas\docs\opt-explore\scripts\15\probe.py'
```

汇编用现有 `asm` 子命令，参数以 `--help` 为准。基准只复跑 A2、G13、C3、G3、B2，沿用 warmup1/timed5/min；输出哈希一致，差异 ≥2 倍才下性能结论。回归动态整数、Optional、容器别名、嵌套 dict/list、闭包、生成器、GC/RC 和异常测试；记录 buffer/list/dict/RC/GC 计数、RSS 与工作集。每个新表示带独立开关和旧路径 fallback。

## 7. 优先级

- **P0**：G13 连续 i32 索引、循环不变量和边界外提；窄 buffer dtype 补齐或显式拒绝；A2 汇编/perf 归因。最小第一步是可开关的 i32 连续 load/store 内核，不改对象头。
- **P1**：typed scalar cell；C3 受限最终类 SoA/专用数组；G3 在计数证明后做稠密标量表。
- **P2**：NaN-box、`list[f32]`、紧凑 RC 头和指针压缩，待 P0/P1 真实热点与迁移成本明确后推进。
