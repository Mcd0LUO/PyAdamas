# 73 — R30 性能：str builder 形态融合（str_build Ir −17.5%、pin 1.43→1.23、fasta 不回退）

> 主题：str_build 1.4x / fasta 1.01 的剩余部分。R27 结论是「transform 循环 = 插入/join 分配 +
> 比较分支的延迟瓶颈，真正杠杆是 builder 形态融合（跳过中间 list，直接写结果字节缓冲）」。
> 本轮把这条做成通用优化：对 R26 join-own 已识别的 `parts=[]; …append…; "".join(parts)` 形状，
> 进一步把 list 换成字节 builder —— append 内联直接写一个字节，join 收尾一次分配成 str。

## 0. 开关

- `PYADAMAS_STR_BUILDER`（默认 `-O2` 起开；`=0` 回退到 R26 的 `JoinOwn(44)`，产物逐字节一致）。
  已登记 `tools/config_registry.def`、`src/driver/build_cache.cpp` 环境指纹、模块清单行 `strbuilder`。
- 降级：`src/lower/list_suffix.cpp` 的 `str_join_own_refine`（fail-closed）；运行期：
  `runtime/rt_list.c` 的 `pa_sb_append` / `pa_sb_finish` + `pa_str_method` case 45；
  后端：`src/backend/inline_containers.cpp` 的 `gen_sb_append_inline`。

## 1. 形态与实现

R26 的融合条件原样保留（槽两次写、load 消费白名单 = append/本次 join/出口 dec），叠加：

1. 槽静态类型是 `list[str]`（元素只有 str ⇒ 列表不可能成环）；
2. join 分隔符是编译期空串；
3. 创建点是空列表字面量 `list.new{}`，结果只被初始化 store 与临时栈记账消费；
4. 每个 append 的值静态类型是 str、至少一个 append。

满足时改写：`MakeList.imm 1→0`（kind 0 未跟踪分配，data 当字节缓冲）、
所有 `pa_list_append` → `pa_sb_append`、join op 44→45（`StrOp::SbFinish`）、
删掉出口的 list dec（收尾时转交）。

运行期表示（复用 PyAdamasList，不新增堆对象种类）：`len` = 已写字节数、
`cap` = 槽容量（字节容量 = cap×8）、`bits_cap` = 已写码点数（pub 累加器）；
kind 0 的 `heap_bits` 恒 NULL，`list_destroy` 不碰 `bits_cap`。元素引用在 append 时
立即释放（非驻留串 `pa_rc_dec`），不留在缓冲里。收尾 `str_alloc_raw(len)` + 一次 memcpy +
`str_seal_n(pub)` 后 `pa_rc_dec(builder)`。

append 内联快路径（容量够 + 单字节 + 驻留元素）：写一个字节 + `len/pub` 各 +1，
无 call/ret；扩容、多字节、堆元素落回 `pa_sb_append`。「已知单字节驻留」的 vreg
（`str(x%C)` 的 char_tab 结果、单字节字面量）连长度/rc 检查都省掉 —— 这是 build_line 的形态。

## 2. 实测（callgrind Ir）

| 用例 | 基线 | 本轮 | 变化 |
|---|---|---|---|
| str_build | 458,157,853 | **377,885,592** | **−80,272,261（−17.52%）** |
| fasta | 3,186,661 | **3,164,112** | **−22,549（−0.71%）** |

str_build 分解（self Ir）：`pa_str_method` 95.96M→4.36M、`pa_sb_finish` +6.07M、
`rc_link`+`rc_unlink` 22.70M→0、`list_buf_grow`/`list_destroy`/`pa_list_append` 全部出榜、
`rc_alloc_core` 28.62M→21.12M、`pa_rc_dec_slow` 24.95M→22.04M；
`transform_2` 136.69M→178.93M、`_pa_main` 93.26M→121.24M（append 内联进循环体，
原 join 填充与列表趟移到这两处之外）。

墙钟（realistic pin-min，同机交替，9 轮，loadavg ≈4.4，CPU 90/78 各自绑核）：

| 口径 | PyAdamas min | Go min | pa/Go |
|---|---|---|---|
| 基线 | 62.22 ms | 43.60 ms | 1.43 |
| 本轮 | **53.18 ms** | 43.14 ms | **1.23** |

fasta 墙钟 A/B（15 轮 ×20 burst，taskset 同核）：min 比 0.994、median 比 0.992（不回退）。
12 基准 + realistic 其余用例的 -O2 产物与基线逐字节相同（只有 str_build/fasta 变化）；
realistic 抽测两个其他用例（pin-min 各 7 轮 A/B）：queue_sim 42.74 vs 42.88 ms、
sort_struct 273.90 vs 274.06 ms —— 持平（噪声内）。

## 3. 正确性 / 闸门

- `-O0` 不触发（-O2 起默认），difftest 覆盖「无融合 vs 有融合」两侧语义。
- `PYADAMAS_STR_BUILDER=0` 的 -O2 产物与基线逐字节相同（str_build、fasta 实测 cmp）。
- 闸门：run suite **805/0**（重构前同语义版本；最终版 quick 子集 + 全量 difftest 复跑）、
  difftest **735/0**、check_size / check_structure（AsmGen 255 方法 67 字段）/
  check_config_registry / check_str_ops 全绿（新增 `StrOp::SbFinish` 已在
  `tools/check_str_ops.py` 的 COMMENT_PREFIX 登记）。
- ASan 定向（`build --asan`，私有 rt_asan.o）：str_build、fasta、覆盖用例
  （多字节元素、多位数 str(int)、GC 阈值 1MB 压力）rc=0 无报告。
- 专门用例验证输出逐字节 = CPython：ASCII 单字节、多位数（堆串）、非 ASCII（多字节）、
  条件分支 append（transform 形态）、空 join、GC 压力循环。
- 安全性：槽类型 list[str] ⇒ 元素只有 str、列表不可能成环，kind 0 未跟踪分配不会被 GC
  当根扫描（`gc_mark_direct` 对非 YOUNG/非 IMMORTAL 头直接返回）；元素引用在 append 时
  释放，与「join + list_destroy」的释放时机不同但总次数一致；列表不逃逸、收尾 dec 与
  join 之间无可抛异常指令（沿用 R26 论证）。

## 4. 边界 / 未验证

- **多字节动态元素**（如非 ASCII `s[i]` 拼串）走运行期 `pa_sb_append`：每元素一次调用，
  比 R26 的「存指针 + join 填充」可能更慢。当前不按静态长度做成本模型（无法静态知道），
  典型 ASCII 逐字符 builder 是快路径；若后续出现非 ASCII 拼串热负载，需要加「按已知长度
  选择融合」或运行期降级（记录慢 append 次数 → 太晚）。
- 未跑：全量 ASan 套件（runtime 改动；本轮只做定向 ASan）、12 基准 pin-min（lead 跑）、
  win64 闸门。
- 编译期成本：pass 为线性扫描，实测编译器构建时间无感（未单独计时）。
- 负结论：无。若只看「append 固定成本」不融合（只优化 list alloc/grow），预估上限 ~2%，
  真正收益来自消除 join 第二趟填充，故本轮直接做形态融合。