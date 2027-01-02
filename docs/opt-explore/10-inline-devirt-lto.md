# 10 · 内联、函数特化、去虚化与 LTO

> 工作树快照（含未提交改动）；只读探索。数字来自 `build/ultra-result.md`；实测见第 6 节。

## 0. 汇总卡片

- 一句话根因：热路径的容器/`buffer`/stdlib/跨模块调用仍走运行时 C ABI 或通用虚派；内联只按固定 IR 指令数与结构门槛决策、无调用边热度，PGO 仅用于块布局，LTO 仅在显式开关下替换极窄整数叶——三者都未到达内联阈值/类型特化/跨模块摘要。
- 最大收益（原语实测，非整用例）：`buffer[float]` 写+读 **262.8→54.2ms（4.85×，min3，各 200 万次）**。若 buffer 访问占 A5 内核 30–50%（**估算，未剖析**），9133ms 约可到 **4.8–7.0s**，难度 **M**；G7（1686ms，约 2400 万次 `buffer_i32` 访问，`pya/main.py:1381-1397`）估算约 **770–1200ms**。G5（502.4ms）跨模块 heapq+list 调用，组合方案估 **1.2–1.5×（≈335–420ms）**，难度 **M/L**。
- 现代模式（≤4）：**PGO 调用边/热阈值+热冷分离**（LLVM）；**类型反馈推测去虚化+守卫+AOT 内联缓存**（PEP659/CHA-RTA/IC）；**ThinLTO 式摘要+IPA-CP/参数提升**（LLVM/GCC）；**按类型特化克隆与单态化**（Truffle/Rust/Go）。
- 优先级：**P0** buffer 下标展开；PGO 调用边驱动内联；守卫去虚化门槛的实测放宽。**P1** LTO 泛化与 heapq/list 特化；AOT 多态 IC/关键字绑定。**P2** 热冷分离、死参/常量克隆、系统化单态化。

## 1. 结论摘要

1. 内联是无热度的结构启发式：`INL_MAX_INST=48/BLOCKS=12/SITES=24/GROWTH=256`（`src/opt/inline.py:5-8`）；闭包/EH/生成器/可观察帧/未知 ABI/递归/多写全局被排除（`:122-139,950-963,985-986`）；`call.rt` 不进调用边，故容器运行时函数不会被内联（`:227-265,936-946`）。
2. `selfun` **不是类型特化**，只是标量自递归有界展开：仅 `int/bool`、白名单算子、2 层（`src/opt/selfun.py:5-21,124-161`）。类型特化在 lower（如 `list[int]` 标量比较，`stdlib/heapq.py:17-21`）与 RC 特化 pass（`src/opt/registry.py:27`）。
3. 去虚化只覆盖静态单态的整数叶（1 参/单块/≤48 类形状）或≤2 候选、≤2 参、≤32 指令、≤4 块的守卫直调（`src/backend/o2_devirt.py:73-176,265-285,333-359`；调用点 `src/backend/func.py:673-674`）；无类型反馈。`Any` 走名称表+运行时 IC（`docs/design/m3-dynamic-call.md:21-27,60-69`）。
4. PGO 仅块计数→分支概率/布局，且仅入口、Linux、≥3 块、非生成器/EH（`src/backend/pgo.py:73-115,328-353`；`docs/design/pgo.md:23-30,73-88`）。LTO 为 Linux 显式开关，仅单 import、`__pa_main`、整数叶、支配关系严格证明（`docs/design/lto.md:13-50,146-158`；`src/driver/cli.py:490,559`），且与 PGO 互斥（`pgo.py:268-270`）。
5. 基准写法修正：B4/B5 **未用 csv/json**（`pya/main.py:4-9` 仅 `sys/time/math/os/heapq/net`）；B4 是手写字节扫描（`:342-381`），B5 是手写 `JsonAgg`（`:384-437`）。json 由 `pa_json_*` C 操作码承担（`src/lower/json_calls.py:1-10,56-63`），`csv.py` 为纯 Python 急切实现（`stdlib/csv.py:1-23`）。"stdlib 调用层级"对当前 B4/B5 不成立。

## 2. 现状与证据

**内联/selfun。** 内联在默认 IR 顺序 `fold` 后、`self_unroll` 前（`registry.py:20-29`），两轮扫描并先把可解析 `call` 改 `call.direct`（`inline.py:999-1006`）。全局函数须唯一 `store.global` 且初值唯一 `func.addr`（`:179-217`）；跨模块调用经 import 表/模块全局解析，`devirt_module` 也只把唯一 ABI 匹配的全局值改为 `call.direct`，仍是模块间符号调用（`src/lower/pymod_dispatch.py:105`、`src/lower/call2.py:650-664`）。克隆要重映射槽/vreg/CFG 并在各 return 补 RC 释放（`inline.py:342-448,683-745`）。**全程无调用频次/边/PGO 输入**。`selfun` 首層 3 块/2 站点/24 指令、二层 12/4/96，返回与全部形参必须为标量（`selfun.py:130-161`）。

**容器与 buffer。** `buffer` 写/读分别调 `pa_buffer_set_i64/f64`、`get_*`（`src/lower/call_b.py:712-730`、`src/lower/expr_gen.py:240-247`），后端仅做参数寄存器排布、仍发 call（`src/backend/emit.py:597-601`）。运行时做 magic/负索引/越界检查、`elem_kind` 三分支与 f32↔f64 转换（`runtime/selfhost/buffer_mod.py:150-215`）；`call.rt` 不进内联调用边。list/dict 方法同样是运行时调用：`pa_list_append`（`builtin2.py:366`、`comp.py:304-319`）、`pa_dict_get/set`（`call2.py:167-175`、`builtin3.py:866`）、关键字打包 dict（`methodargs.py:340-356`）。但已有专用快路径：list data pointer、`index.get.unchecked`、`o2_append`、整数 list fold/swap（`sequence_ops.py:30-40`、`o2_devirt.py:377-502,880-1115`）。`for c in bytes` 先整体 `pa_bytes_to_list` 物化再按 list 迭代（`for_cls.py:74-83`），O2 可把条件满足的索引改为 unchecked（`:144-188`）；str 游标走 `pa_str_char_at_cursor`（`:152-153`）。

**heapq/G5。** `heappush_max` 内联比较循环但保留 `heap.append`（`stdlib/heapq.py:157-177`）；`heappop_max` 自带 sift 但保留 `heap.pop()` 与 `len`（`:112-133`）；最小堆 `_siftup/_siftdown` 仅被 `heappush/pop/heapify/...` 调用（`:24-96`）。主程序跨模块 `import heapq`（`pya/main.py:8,1363-1373`），常规内联不跨模块；LTO 因 list/len/多块/非整数签名及调用点在 case 函数内而不适用（`lto.md:42-50,146-156`）。模块内 `_siftup` 是否被内联未实测（可能贴近指令/块上限），**不断言**。

**PGO。** 训练探针为块入口 `lock incq`，仅入口、Linux、O2/3、非生成器/包装器、无 handler、块≥3 的函数（`pgo.py:73-115`）。消费时由后继块计数算分支概率，仅用于布局排序（`:328-353`）；profile 只有 `block f b count`（`docs/design/pgo.md:100-121`），无调用边/被调函数/调用点字段，`inline.py` 不读 PGO。非入口模块、Win/AArch64/asan 忽略；与 LTO 互斥。CFG 摘要在首轮变换前采集并强校验（`pgo.py:40-63,297-325`、`pgo.md:116-121`），而内联会改变块结构（`inline.py:816-864`），**用块号驱动内联前必须解决稳定调用点/函数级映射**。roadmap 亦把 PGO 无广泛收益、LTO 不可外推、P43/P44 前置列为已知事实（`docs/design/roadmap.md:44,107-116`）。

**LTO 与 IC。** LTO 仅支持单 import、无别名/反射/默认参数/varargs/装饰器的模块，函数须 int 形参/返回、单块、纯参数二元运算；入口仅 `__pa_main` 且需支配关系证明（`lto.md:28-89`）。替换仅常量/参数移动/整数二元，保留 import、初始化、RC 与参数副作用（`:79-89`）；不支持 list/类/float/异常/生成器/多块/嵌套调用/div-mod-pow 等（`:146-158`）。动态 `Any` 每站点有 `site_id` 与类 id+函数缓存，命中直调、未命中 MRO 解析并回填（`m3-dynamic-call.md:14-27,60-69`；`rt_api_values.h:226`、`runtime/selfhost/class_dyn.py:38-41`）。多态升级程度两份文档不一致（`m3` 称覆盖式单态、`static-boundary.md:83-89` 称 2 路），**以磁盘 runtime 为准**；float 签名还需动态包装装箱/拆箱（`m3:29-44`）。

## 3. 根因（按影响排序；数量级为估算）

1. **运行时 ABI 与校验/分派未在热循环展开**：buffer 实测 4.85×，`call.rt` 不内联，list/dict 与 append/pop 普遍为 C 调用。若 buffer 访问占 A5 内核 30–50%，端到端约 1.3–1.9×（**假设，需采样验证**）。
2. **内联/特化缺热点—代价—体积闭环**：固定阈值与保守的 RC/未知/递归排除使 stdlib 与带容器参数函数难以克隆；PGO 无调用边且仅入口。对 G5/G7/H2/H3 等小调用+容器密集型，保守估 **1.2–2× 上限，未达 2× 断言门槛**。
3. **去虚化只吃最小单态叶子，且无类型反馈**：多参/多块/异常/回调/`Any`/kwargs/float 包装保留通用路径。B5/H3 更可能的主成本是字节扫描、分配、字符串/数字转换；**若实际无类层次虚调或 csv/json 库调用，本分区收益可能在噪声内，未定论**。
4. **跨模块与反馈机制隔离且默认关闭**：LTO 不覆盖容器/stdlib/多模块/PGO 叠加，训练热点无法驱动模块间内联或特化克隆。

## 4. 可借鉴现代模式（均为纯 AOT 形态）

1. **PGO 调用边+热内联阈值与热冷分离**：LLVM profile summary 与热调用阈值（https://llvm.org/docs/PGOInstrProf.html ）；热冷分离按 profile 抽冷块（https://reviews.llvm.org/D50658 、https://llvm.org/doxygen/BasicBlockSections_8cpp_source.html ）。映射：块计数扩为调用边/函数计数，内联按热度与克隆体积决策；异常/初始化走 cold section。
2. **类型反馈推测去虚化+守卫+AOT IC；CHA/RTA**：PEP 659 自适应特化（https://peps.python.org/pep-0659/ ）；经典 IC（https://dl.acm.org/doi/10.1145/117954.117974 ）；CHA（https://dl.acm.org/doi/10.1145/193209.193232 ）、RTA（https://dl.acm.org/doi/10.1145/236337.236371 ）。映射：离线类型分布/整程序类层次选候选，生成守卫+特化克隆/直调，失败回退既有 vcall 或运行时 IC（非解释器）。
3. **ThinLTO 摘要与 IPA-CP/参数提升**：ThinLTO 按摘要做导入与热函数决策（https://clang.llvm.org/docs/ThinLTO.html ）；GCC IPA-CP 常量传播/克隆（https://gcc.gnu.org/onlinedocs/gcc/Interprocedural-optimization-passes.html ）；LLVM IPSCCP/ArgPromotion（https://llvm.org/docs/Passes.html ）。映射：`lto.py` 摘要升级为类型、容器元素、副作用/RC、调用图、常量参数；先修 P43 模块失效/循环导入/可变绑定。
4. **按类型特化克隆与单态化**：Truffle 节点特化（https://dl.acm.org/doi/10.1145/2670979.2670993 ）；Rust 单态化（https://rustc-dev-guide.rust-lang.org/backend/monomorph.html ）；Go GC shape stenciling（https://go.dev/doc/go1.18 ）。映射：把比较器、回调、容器形状、迭代器做成带守卫的编译期克隆，未覆盖类型走通用实现；体积由热度与上限约束。

## 5. 落地方案（均可独立回退）

| # | 方案与改动位置 | 难度 | 语义/风险 | 预期收益与依赖 |
|---|---|---|---|---|
| 1 | **buffer 下标展开**：`call_b.py:712-730`、`expr_gen.py:240-247` 生成 data 指针/归一化/边界/kind 常量分支，失败保留 `pa_buffer_*`；参考 list 布局 `o2_devirt.py:476-480` | M | 负索引、越界、f32 位模式、异常顺序、RC/生成器；冷路径必须保留 | 原语 4.85×；A5/G7 条件性 1.3–2.2×（估算）。无外部依赖，**最小第一步** |
| 2 | **PGO 调用边/函数热度→内联阈值**：扩 `pgo.py`、`tools/pgo.py`、profile 格式与 `inline.py` 成本模型；先解决稳定调用点 id 与内联后 CFG 映射、非入口模块计数（`pgo.py:73-88,277-279`） | M/L | 陈旧 profile 必须失效；训练负载需含留存/反向集（roadmap P44）；无 profile 时阈值不变 | G5/G7/H2 等的收益需实测，保守 1.1–1.5×；需 P44 流程与消融开关 |
| 3 | **守卫去虚化门槛按热度放开**：`o2_devirt.py:157-176,265-285` 先只读统计，再对无 EH/无 RC 写回、参数≤2 的多块方法白名单直调；候选顺序用离线类型分布，失败仍 `gen_vcall` | M | 借用/RC 顺序、kwargs/默认值、float 包装；不得为命中率放宽异常 | 仅当方法调用占比高时有效；无采样不承诺倍数 |
| 4 | **LTO 摘要泛化/stdlib 特化（P43）**：`driver/lto.py`、`compiler.py` 增加类型/容器/RC/调用边/参数常量摘要；优先 heapq sift、list/dict 标量访问与 append/pop 证明 | L | 模块缓存、循环导入、可变全局、异常与别名；仅 Linux 显式开关，Win/AArch64 不启用 | G5 估 1.2–1.5×（估算）；依赖 P43 摘要正确性与多模块编译 |
| 5 | **AOT 多态 IC 与参数绑定**：多态缓存/离线候选；`methodargs.py:340-356,435-528`、`indirect.py` 减少 kwargs/varargs 打包 | M | float 装箱、`**kwargs`/默认值、缓存体积；慢路径保留名称解析与 TypeError | 主要惠及 `Any`/回调/关键字程序；静态类型化的 B4/B5 收益有限 |
| 6 | **热冷分离、死参/常量克隆、单态克隆（P2）**：x86 后端 cold section；跨模块参数提升；按容器/比较器/回调克隆 | L | 代码体积、编译时间、跨模块 ABI；逐项开关与回归 | 偏 I-cache/体积；需 #2/#4 数据支撑，不默认开启 |
| 7 | **基准写法/语言缺口**：B4/B5 是手写扫描，另建真实 csv/json/heapq-key 小用例；评估 bytes 零拷贝迭代（当前物化见 `for_cls.py:74-83`） | M | 不得改算法或按用例名硬编码（roadmap 验收规则） | 用于校准后续优化；可能暴露独立的分配/拷贝成本 |

## 6. 验证与度量

已执行（Win11、`build\win\pyadamas.exe` O2、n=2e6、3 轮 min）：

```powershell
$env:PYADAMAS_STDLIB_DIR='D:\code\py\PyAdamas\stdlib'
& 'D:\code\py\PyAdamas\build\win\pyadamas.exe' build -O2 `
  -o docs\opt-explore\scripts\10\probe_buf.exe `
  docs\opt-explore\scripts\10\probe_buf.py
& docs\opt-explore\scripts\10\probe_buf.exe
# buffer_ms 262.8396 / list_ms 54.1923 / ratio 0.2062
```

`asm` 导出确认热循环各有一条 `call pa_buffer_get_f64/set_f64`（脚本与 `.s` 在 `docs/opt-explore/scripts/10/`）。不重跑整套 ultra；定向用例单次 <2s，同机绑核、warmup+≥15 轮并报 median/min（`roadmap.md:136-140`），<2× 仅记"噪声内"。正确性回归 `tests/run`、`tests/modules` 及 LTO/PGO 现有负例（`lto.md:129-141`、`pgo.md:123-136`），重点：负索引/越界/f32 转换/异常顺序/RC/生成器/kwargs/跨模块缓存。默认开启需≥2 个异源负载、关键项回退≤3%（`roadmap.md:141-145`）。Linux LTO 行为本 Win 环境无法实测，需在 Linux 补 `bootstrap/test_lto_native.py`。

## 7. 优先级

- **P0**：①buffer 下标展开（M，有 4.85× 原语证据，可独立回退）；②PGO 调用边+稳定调用点映射与内联阈值（M/L）；③调用点统计驱动的守卫去虚化门槛实验（M）。
- **P1**：④LTO 摘要泛化与 heapq/list 热点特化（L，先修 P43）；⑤AOT 多态 IC、kwargs/varargs 专用绑定（M）；bytes 零拷贝迭代实验（M）。
- **P2**：⑥热冷分离、参数提升/死参/常量克隆、系统化单态化（L）。
- **最小可行第一步**：#1。若端到端不足 1.3×，停止外推，转 PGO 调用边或数值/SIMD 分区，不扩大固定内联上限。
