# NaN-boxing 设计与可行性量测（M4，0.914 起步）

> 归档：原 `docs/nan-boxing-design.md`（2026-12-18 归档）。当前文档入口见 [docs/index.md](../index.md) 与 [docs/testing.md](../testing.md)。

> 状态（0.949）：**基础设施已完整、int-tag 实验模式与默认路径全量对齐（640/7）**，但仍为
> **opt-in**——默认路径表示不变。已落地：编解码原语、全堆指针/真 big 打 tag、tag 通道与 int-tag
> 共存、边界行内化。未落地：float-raw（裸 double 位模式），因为「静态容器（`list[int]` 等）
> 零拷贝重解释为 `list[unknown]` 时元素是裸 int64」，与「未标记字 = 裸 double」冲突，需要先
> 解决容器重解释的元素编码语义。目标仍是 `Any` 域单一 64 位表示：删掉 CPYFLOAT 装箱/解盒/TLS
> 标志协议，并把 `pa_unknown_is_heap` 从 RC 索引哈希探针降为一次 tag 判断。

## 1. 现状：unknown 域（Any/object/动态容器）表示

- 非堆标量（int/bool/None）：64 位机器字直存；
- float：CPYFLOAT 盒（8 字节 payload 的堆对象，`pa_any_from_f64` 装箱，256 槽常量缓存）；
- 堆指针：payload 指针直存；判堆靠 `pa_unknown_is_heap` → `rc_index_has`（哈希探针）+ exact-RC 回退。

## 2. 量测（`PYADAMAS_ANY_STATS=1`，本轮新埋点）

计数点：`pa_any_from_f64`（含 cache 命中/分配）、`pa_any_to_f64`、`pa_unknown_is_heap`。

| 负载（100k 次） | from_f64 | cache_hit | alloc | to_f64 | is_heap | 耗时 |
|---|---|---|---|---|---|---|
| 跨模块 `f: Any` float 回调（cbmain，含启动） | 100000 | 99999 | 1 | 0 | 100003 | 33ms |
| `Any` 域 float 算术循环 `u = u + 0.5` | 100001 | 0 | **100001** | 100000 | **400005** | 51ms |
| 未标注 list append float（推断成 list[float]） | 0 | 0 | 0 | 0 | 1 | 20ms |

解读：

- 回调场景的 box 是**同值命中缓存**，但每轮仍有 1 次 from_f64 + 1 次 is_heap 探针；
- 真正的「新值」场景（Any 算术/循环）每轮 **1 次堆分配 + 4 次 is_heap 哈希探针**，这是 NaN-boxing 的
  主要收益面；
- `is_heap` 在 Any 回调里也是每轮一次，NaN-boxing 后降为 tag 判断（无哈希）。

## 3. 编码提案（单一 64 位）

```
0xFFF8_pppp_pppp_pppp   heap pointer（payload 指针低 48 位；x86-64 用户态 VA 47 位足够）
0xFFF9_vvvv_vvvv_vvvv   tagged int（低 48 位符号扩展；|v| >= 2^47 的 int 装箱成 CPYINT）
0xFFFA_0000_0000_000x   bool / None / 其它立即数（x=0 None, 1 False, 2 True）
其它                     raw IEEE-754 double（NaN 统一成 canonical NaN）
```

- 判堆：`(w >> 48) == 0xFFF8`，O(1)，不再查 rc_index；
- int：常态小整数内联、无分配；超大 int 走盒（现有 big/box 基础设施可复用）；
- float：内联，无分配、无缓存、无解盒；
- NaN 语义：NaN 的 payload 不保证保留（`is` / repr 目前也不保证），文档里写清。

## 4. 影响面清单（迁移要逐项过）

1. **生产者**：lowering 的 `coerce(..., unknown)`（int/float/str/指针→unknown，含实参、容器元素、
   字段、异常值、返回值）；shim 的统一调用约定（float 实参/返回值）；动态方法解析返回；
   模块全局 unknown 槽。
2. **消费者**：`pa_any_*` 全部（算术/比较/真值/isinstance/str/float/int 转换）、print/format、
   `len`/迭代、`pa_unknown_is_heap` 的调用点（dec/inc/cleanup 探针、dict saw_heap）、
   GC 的保守扫描（tagged pointer 要能识别并还原；raw double 不能误判成指针）。
3. **容器**：list/dict 的 unknown 元素读写（8 字节字不变，但要按新编码 decode）、异构容器
   kind 升级逻辑、dict key 哈希（float/int 相等语义要保持）。
4. **接口/ABI**：跨模块函数 unknown 形参/返回、闭包捕获 cell、异常对象；编解码必须只在一处，
   否则跨模块混表示。
5. **删除项**：CPYFLOAT kind / any_float_box / 256 槽 float 缓存 / `pa_dyn_argbox` 与
   `pa_dyn_ret_f64` TLS 协议（0.908/0.909 的 `ret_raw_f64` 提示也可随之下线）。

## 5. 迁移阶段（每阶段独立可回退、全量套件 + ASan 通过）

1. **编码原语 + 检查模式**：加 `pa_any_encode_int/f64/ptr`、`pa_any_decode`；新增
   `PYADAMAS_NANBOX_CHECK=1` 在 decode 处断言 canonical 编码，先不改表示（本阶段只是审计工具）。
2. **生产者切换**：coerce/shim/容器写入全部走编码；同时消费者入口先按「旧/新」双解码
   （`PYADAMAS_NANBOX=1` 开关），用全量套件抓漏网的 raw word。
3. **消费者切换 + GC 扫描**：`pa_any_*`、GC 保守标记、dict/list 探针改 tag 判断；删 CPYFLOAT
   与 TLS 标志协议。
4. **验收**：`Any` 回调分配数 0、`is_heap` 探针消失；C1/`cbacc`/`nan_bench3` 基准回归；
   `checkall --full` + ASan 全量；`mn_cpu_scaling` 不回退。

## 6. 风险与回退

- 48 位 int 上限：超大 int 需要装箱路径，先统计真实语料里 |v|≥2^47 的频次（预计极低）；
- GC 保守扫描误判：tagged pointer 必须精确还原后走 GC 标记；raw double 的位模式可能落在旧堆
  指针范围，需要「tag 优先」的判定顺序；
- 跨模块混表示：接口版本/ABI 号必须提升，旧 `.mod.o` 缓存要按 ABI 失效（已有 toolchain 摘要机制）；
- 回退：编码切换放在单一编译宏/开关后，任何阶段可回到 0.913 表示。

## 7. 本轮交付

- `PYADAMAS_ANY_STATS=1` 埋点（零开销当关：计数分支用 `__builtin_expect(...,0)`）；
- 上表量测与本文档；默认表示/生成代码不变（`checkall --quick` 与全量套件保持绿）。

### 0.915 阶段 1 落地：编解码原语 + 分类普查 + `PYADAMAS_NANBOX_CHECK`

**改动（不切换表示）**：

- `pa_any_encode_int/f64/heap`：unknown 域**生产者唯一入口**（当前仍是旧表示：int 原样、float 装箱、
  堆指针原样）；阶段 2 切表示只改这三个函数；
- `pa_nanbox_tagged_ptr/untag_ptr`：新表示原语（`0xFFF8 | 低 48 位`）先就位，尚未接入；
- `any_decode` / `pa_dyn_unbox_f64` 入口按值分类普查（stats 开才计数）：legacy heap / small int /
  raw word / **raw double-like（审计漏点）** / tagged；
- `PYADAMAS_NANBOX_CHECK=1`：遇到「看起来像裸 double」的 unknown 字时打印十六进制告警（不中止），
  用于阶段 2 找漏网的 raw-word 生产者。

**普查结果（100k 次，`PYADAMAS_ANY_STATS=1`）**：

| 负载 | heap(legacy) | small_int | raw_word | raw_double_like | tagged |
|---|---|---|---|---|---|
| 跨模块 `f: Any` float 回调 | 100000 | 0 | 0 | **0** | 0 |
| `Any` 域 float 算术循环 | 100000 | 0 | 0 | **0** | 0 |
| 未标注 list append（推断 list[float]） | 0 | 0 | 0 | **0** | 0 |

结论：旧表示下 unknown 域**没有**裸 double 字泄漏（审计基线为 0），阶段 2 切换后可以用同一工具
确认「所有 float 都已内联、且没有遗留 box 生产者」。

### 0.916 阶段 2a：编码器可产出 tagged 值 + 消费者双解码（默认关）

**改动**：

- `PYADAMAS_NANBOX=1`（运行期）启用新编码开关；默认关，行为与旧表示逐字一致；
- `pa_any_encode_int`：开关开时把 |v|<2^47 的 int 编成 `0xFFF9 | 低 48 位`（0 保持 0，`x is None`
  快路径不变；超界 int 先按旧表示、双解码仍识别为 int）；
- `pa_any_encode_heap`：开关开时编成 `0xFFF8 | 低 48 位`；`pa_unknown_is_heap` 对 tagged 指针
  直接按 tag 命中（**不再查 RC 索引**）；`pa_rc_inc/dec_unknown`、`is_heap_slow` 入口自动 untag；
- `any_decode` 双解码：tagged int / tagged 指针 / 立即数（`0xFFFA`）/ 旧表示（raw int、
  CPYFLOAT、raw 指针）；`pa_any_encode_f64` 本阶段仍装箱（raw double 要等所有 int 生产者切 tagged）；
- 新增 runtime 单元测试 `tests/runtime/nanbox_test.c`（ctest `pyadamas_nanbox`）：旧表示恒等、
  tagged int 往返（含负数）、tagged 指针 is_heap/解码/inc-dec、0=None、超界 int 回退。

**注**：本阶段 codegen 生产者尚未切换，`PYADAMAS_NANBOX=1` 目前只影响运行期编码器（供阶段 2b
接线后的双解码验证）；默认路径与生成代码不变。

### 0.917 阶段 2b（实验 WIP）：codegen 生产者切 nanbox 编码

**已落地（`PYADAMAS_NANBOX=1`，默认关；构建与运行都要设）**：

- lowering：`coerce(X→unknown)` 在 nanbox 模式走运行期编码器——int/bool → `pa_any_encode_int`
  （48 位 tag，0 保持 0；**超 48 位装成 big 并打指针 tag**）、float → `pa_any_encode_f64`
  （裸 double 位模式，NaN canonical 化）、堆类型 → `pa_any_encode_heap`（`0xFFF8 | 低 48 位`）；
- 运行期：`any_decode` 完整识别 tagged int / tagged 指针 / 立即数 / raw double；
  nanbox 模式下 `pa_unknown_is_heap` 对未标记值直接判非堆（**O(1) tag 判断，彻底跳过 RC 索引**）；
- GC：`gc_mark` 对 tagged 指针先 untag（保守扫描/堆负载扫到 tagged 字不会漏标）；
- 模块缓存：工具链摘要并入 `nb:` 标志，nanbox/非 nanbox 的 `.mod.o` 不会互相复用；
- rtfn：新增 AnyEncodeInt/F64/Heap 三个运行时入口（call_rt 参数组、名字表同步）；
- ctest `pyadamas_nanbox` 扩展后通过（tagged int 往返、tagged 指针、0/None、超界 int→big 往返）。

**状态：实验性 WIP，端到端尚不可用。** 已验证：`12_lambda`/`13_gc` 在 nanbox 模式下能跑；
`PYADAMAS_NANBOX=1` 下 Any 算术数值正确。**已知阻塞**：运行期还有一批「`pa_unknown_is_heap(v)`
之后直接按 `v - HDR` 解引用」的站点（全仓 66 处，典型代表 `pa_print_any`/`pa_print_any_repr`/`pa_str_any`），
nanbox 模式下必须先 untag/按新编码解码，否则打印 unknown 会打出 double 位模式
（实测 `print(u)` 打出 4677104967415234560）。

**下一步（阶段 2b 收尾）**：

1. 把 66 处 `pa_unknown_is_heap` 站点分成「纯探针」与「解引用」两类，后者统一走
   `pa_any_heap_ptr(v)`（tag→untag，非 tag 按旧表示）；
2. 打印/格式化/str()/repr() 按 `any_decode` 分类分派（int/float/str/big/other）；
3. 用 `PYADAMAS_NANBOX=1` 跑全量套件 + `NANBOX_CHECK` 找剩余生产者/消费者漏点；
4. 全绿后把编码映射覆盖到异常值/动态容器/shim 参数，再删 CPYFLOAT 与 TLS 协议。

### 0.918 阶段 2b 进展：打印/str/repr 适配 nanbox

**修复的消费者路径**（都只在 `pa_nanbox_on` 时走新分支，默认逐字不变）：

- `pa_print_any` / `pa_print_any_repr`：新增 `pa_nanbox_print_prep` 前置解码——tagged int → `pa_print_i64`；
  未标记非零字 → 按 raw double 用 `pa_print_f64` 打印；tagged 指针 → untag 后继续走既有 heap 分派；0 仍打 0；
- `pa_str_any`：tagged int → `pa_str_from_i64`；raw double → `pa_str_from_f64`；tagged 指针 untag 后走原路径；
- `repr_any_into`（`pa_repr_any`/容器内元素 repr 共用）：同样的 int/raw-double/untag 分派；
- 验证：`PYADAMAS_NANBOX=1` 下 `print(u)`（Any 域 float 算术）从「打成 double 位模式」变为正确的 `50001.5`；
  `13_gc` 通过；`12_lambda` 前 5 行正确。

**仍未通过（阶段 2b 剩余）**：`12_lambda` 的嵌套 lambda 调用（`h(10)(5)`）在 nanbox 模式下返回垃圾值
（4.6e-310），说明「未知返回值的闭包间接调用」路径还有 raw-word 生产者/消费者没适配；需要用
`PYADAMAS_NANBOX=1` 全量跑 `tests/run_tests.sh` 逐个定位，重点怀疑：unknown 返回值的函数值调用、
闭包捕获 cell 的存取、动态容器元素读写。

### 0.919 阶段 2b 收尾：间接调用/函数值的闭包指针 untag

- 后端间接调用（函数值/跨模块导入/闭包）在 nanbox 编译模式下，取代码入口前先把
  `%r11` 高 16 位掩掉（`shl $16; shr $16`）：tagged 闭包指针还原成 payload 地址，
  旧表示指针高 16 位本来就是 0，掩码无副作用；默认（非 nanbox）模式不发射这几条指令。
- 实测 `PYADAMAS_NANBOX=1`：`12_lambda.py` 12 行输出中 11 行正确（`h(10)(5)` 仍返回垃圾），
  说明「函数值/闭包间接调用」这一主路径已通，剩余问题集中在嵌套闭包捕获 cell 的 unknown 存取。

**阶段 2b 现状（诚实口径）**：`PYADAMAS_NANBOX=1` 全量套件约 373/636 通过（其余 OUTPUT DIFF），
默认（不设该环境变量）路径完全不受影响、闸门全绿。剩余失败按根因分类：

1. 闭包捕获 cell（`nonlocal`/嵌套 lambda 的 captured 变量）在 unknown 域读写时混用旧表示；
2. 动态容器（list[Any]/dict[Any,Any]）元素读写、`elem_kind` 判定还有按裸字处理的点；
3. 异常值/动态属性/`pa_dyn_resolve_site` 等动态车道返回的 unknown 值未统一编码；
4. 运行期仍有一批「`is_heap(v)` 后直接 `v - HDR`」的解引用站点（打印/str/repr 已修，剩余列表/字典/
   异常/class 相关）；
5. shim 的 unknown 返回值/实参协议与 nanbox 编码的衔接（boxret/argbox 在 nanbox 模式下应停用）。

**收尾结论**：阶段 2b 的「基础设施 + 主路径」已就位（编译端生产者、decode/is_heap/GC/缓存、打印/str/repr、
函数值间接调用），但全量切换仍需按上面 5 类逐项清扫，预计下一轮继续。阶段 3（删 CPYFLOAT/TLS 协议）
在 2b 全绿后再动。

### 0.920 阶段 2b 排查：剩余失败的主因 = P3 tagged ABI 与 unknown 域的衔接

**本轮修复**：

- lowering 未知被调者的实参在 nanbox 模式下统一编码（int/bool → encode_int、堆 → encode_heap、
  float → coerce 给裸 double）；此前只处理了 float；
- `pa_any_arith`（非 tag 版）结果经 `pa_nanbox_encode_any_result` 编码（int→tag、
  CPYFLOAT 盒→raw double、堆→指针 tag）。

**排查结论**：默认代码生成走 **P3 tagged ABI**（`pa_any_arith_t` 返回 `{value, tag}` 双字，
操作数/结果带并行 tag）。这条通道内部用 tag 判定类型，不需要 unknown 编码，所以 `12_lambda` 的
`h(10)(5)` 在 tag 通道里算出 15 但结果是**裸字**；一旦该值流向 unknown 域（`object` 槽、`print`、
`list[Any]` 等），就缺少「tagged(value,tag) → nanbox 编码」的边界转换：

- 实测 `x: object = 7; y: object = 3; z: object = x + y; print(z)` → 打出 `5e-323`（raw int 10
  被 unknown 打印当 raw double），而 `int(z)` 仍是 10；
- 这不是再补几个 deref 站点能解决的：需要一个**统一边界转换函数**（按 tag 把 value 编成
  unknown 域表示），并在「tag 通道 → unknown 槽/容器/打印/动态调用」的所有落点调用它。

**下一步（阶段 2b 收尾的正确顺序）**：

1. 在 runtime tag 层加 `pa_nanbox_from_tagged(value, tag)`（int/float/str/heap/None 分派）；
2. 在 lowering/backend 的 tag→unknown 落点（槽存储、容器写入、print/str、动态调用实参/返回）
   调用它；可用 `PYADAMAS_NANBOX_CHECK` 扫漏；
3. 然后回到 0.919 遗留的闭包 cell/动态容器/异常值等消费者；
4. 全量 nanbox 套件绿后再进阶段 3（删 CPYFLOAT/TLS 协议）。

### 0.921 阶段 2b：nanbox 模式关闭 P3 tag ABI（临时路线）

**动机**：0.920 定位到 P3 tagged ABI（value+tag 双字通道）与 unknown 域 nanbox 编码之间缺边界转换；
为先把「unknown 域表示本身」验证通，nanbox 模式临时**关掉** tag ABI，全部动态算术/比较/取值走旧
`pa_any_*` 路径 + 我们的编码/解码。

**改动**（只在 `PYADAMAS_NANBOX=1` 生效，默认逐字不变）：

- `src/main.cpp` / `src/driver/build.cpp`：nanbox 模式不再因 lang_gaps/自动探测打开 type_tags；
- `src/backend/codegen.cpp`：nanbox 编译模式强制 `tag_.tags_enabled = false`（本来门控会因模块含
  AnyArith 而启用 P3 改写）；
- 结果：`x: object = 7; y: object = 3; z: object = x + y; print(z)` 从打印 raw int 当 double（5e-323）
  变为正确的 **10**；`print(1.5)` 仍正确；函数/lambda 返回值路径也回到 legacy 表示。

**新发现（下一个阻塞）**：lambda **未标注形参**的调用约定不一致——调用点 typecheck 按推断类型
（如 `func(int) -> unknown`）传裸 int，lambda 体 lowering 却把形参槽当 unknown；legacy 下裸 int 在
unknown 域恰好可用，nanbox 下被 `any_decode` 当 raw double：`g = lambda x: (lambda y: x + y);
print(g(10)(5))` → **10.0**（y 的裸 5 被当 5e-323）。修复方向：未标注形参一律按 unknown 编码
传参（调用点/函数体统一 ABI），或让 lambda 推断类型与 lowering 槽类型严格一致。

**nanbox 全量套件**：376/636 通过、260 OUTPUT DIFF（0.920 为 373/263，略升）。
**默认路径**：checkall --quick 全 PASS（suite 199-0、difftest 137-0、check_size/win64/avx512/mn_skeleton）。

### 0.922 阶段 2b：int-tag-only 路线（nanbox 套件 592/636）

**设计转向（正确性优先）**：`PYADAMAS_NANBOX=1` 先从「int/float/指针全内联」退到
**只给 int 打 tag**：

- int/bool → `0xFFF9 | 48 位`（0 保持 0）；
- float 仍 CPYFLOAT 盒、堆指针仍裸指针（legacy 表示）；
- `any_decode`：tagged int 直接还原；其余值走 legacy 判堆/解盒；
- `is_heap` 撤销「nanbox 下未标记即非堆」的早退（裸指针仍要索引探测）；
- print/str/repr 只前置处理 tagged int，其余走原分派；
- lowering：`unknown→int/bool` 强制 `pa_any_to_i64` 解码（tagged int 不能当裸字当下标/计数）。

**效果**：消除了「raw double 与 legacy 裸 int」的歧义，`12_lambda`（含 `g(10)(5)`）、函数返回 lambda、
Any 域算术/打印全部正确。**nanbox 全量套件从 376/636 → 592/636（55 个 OUTPUT DIFF）**。

**剩余 55 个失败分类**：

1. **type_tags 特性测试（约 13 个，按设计预期失败）**：nanbox 模式强制关 P3 tag ABI，
   `328_type_tags_isinstance` / `329_type_tags_repr` / `330_type_tags_pprint` / `331_type_tags_rc` /
   `266_p3_gen_tag` 等依赖 tag 内省的用例在 nanbox 下无法通过；
2. **tagged int 漏进静态 int 路径（约 30 个）**：典型 `106_textwrap`（`text[j]` 收到 tagged 44 的裸字，
   被 `< 0` 判负抛 IndexError）、`any_callback_float_ret`（float 返回路径收到非 float unknown）、
   `489_unknown_kind_eq`、`520_alloc_churn`、`83_collections` 等；
3. **剩余容器/异常/动态属性边界（约 12 个）**：`205_dict_scalar_destroy`、`208_cpy_json`、`517_json_dynamic`、
   `257_dynattr_cross`、`265_object_slot_upgrade`、`397_big_unknown` 等。

**下一步**：

1. 排查 tagged int 进入静态 int 槽的路径（优先 textwrap 复现：`while j < n: text[j]`，j 为静态 int 却收到
   tagged 44）——重点看默认参数、类字段、方法返回、`ret_raw_f64` shim、动态调用参数协议；
2. 修 `any_callback_float_ret`（unknown→float 返回值路径）；
3. 清容器/异常/动态属性残余；
4. 再开 type_tags（tag 通道与 nanbox 编码统一）→ 目标 636/636；之后阶段 3（float-raw、删盒、删 TLS 协议）。

### 0.923 阶段 2b：unknown 下标归一 + 剩余 51 个失败盘点

- `lower_subscript` 的通用 IndexLoad 路径：下标静态类型是 unknown 时先 `coerce(idx, unknown, int)`
  （nanbox 下会发 `pa_any_to_i64` 解码 tagged int；legacy 下 coerce 直通、IR 不变）；
- 效果：nanbox 全量套件 **596/636**（0.922 为 592/636）；textwrap 的 `_split_hyph` 正确，
  `['the',' ','quick',...]` 切块恢复；
- 仍失败 51 个，其中 textwrap 继续在 `_dedent` 的 `l1[i]` 崩（`mov 0x10(%rdi)` 按 **list** 布局读 str）：
  说明 nanbox 模式下有路径让后端把 str 下标当 list IndexLoad 发射（容器静态类型/下标判定需继续查），
  另有约 13 个 type_tags 特性用例（nanbox 关 tag ABI，按设计预期失败）与约 37 个容器/异常/动态属性边界。

**默认路径**：checkall --quick 全 PASS（suite 199-0、difftest 137-0、check_size/win64/avx512/mn_skeleton）。

### 0.924 阶段 2b：is_heap 负数快判 + push 阻塞记录

**push 状态**：`git push` 失败——`git@github.com: Permission denied (publickey)`；本机没有 SSH key、
未安装 `gh`、无 credential helper。**需要用户提供推送凭据**（或自行在本地 push）；
本地 master 已提交到 0.924，树干净。

**运行期修复**：`pa_unknown_is_heap` 在 nanbox 模式下对**负数**直接判非堆——int-tag-only 的 tagged int
高位一定是 1（0xFFF9…，int64 负数），此前会拿它减 RC 头做 `rc_index_has` 哈希探测（假指针，可能
读到坏内存/污染索引）。裸堆指针恒为正，所以该快判安全；默认模式（`pa_nanbox_on=0`）不生效。

**textwrap 深挖（下一步主线）**：

- 0.923 修好 `_split_hyph` 后 `wrap/fill` 继续在 `_dedent` 的 `l1[i]`（stdlib/textwrap.py:506）崩：
  `-O0` 下 gdb 显示调用 `pa_list_get`，而传入对象的内存布局像 **str**（payload 是字符字节），
  即该 IndexLoad 的容器静态类型判成了 list，或对象已被释放/复用（UAF 迹象）；
- nanbox 模式仍 596/636；该崩溃与 0.922/0.923 的 ABI 改动无直接对应，需单独定位（怀疑：
  `coerce`/借用路径在 nanbox 下的 vreg/槽类型与对象实际类型不一致，或 tagged int 参与 RC/GC 的
  漏 retain 导致对象被回收）。

### 0.925 阶段 2b：堆值 unknown 编码保留原类型（修 textwrap 崩溃）

**根因**：`x: str = <堆表达式>` 这类标注赋值在 lowering 里目标类型先解析成 unknown（typecheck 未回填），
依赖 `store_slot` 的「未知槽首次收到已知类型值 → 升级槽类型」。nanbox 的 coerce 把堆值包成
`pa_any_encode_heap` 调用后结果 vreg 类型是 unknown，**升级判定失效**：槽停留在 unknown，后续 `x[i]`
被当成 list 下标发射 → `pa_list_get(str)` 段错误（textwrap `_dedent` 的 `l1[i]`）。

**修复**：堆值的 unknown 编码在运行时就是原裸指针（表示不变），coerce 返回时把 vreg 类型 `retype`
回原堆类型 → 槽升级恢复、`str[i]` 正确走字符串下标路径。

**效果**：textwrap 106 用例恢复（`fill/wrap/dedent/indent` 输出与期望逐字节一致），
nanbox 全量套件 **605/636**（0.923 为 596/636）。

**push 状态**：本机到 github.com:443 的 TCP 连接超时（api.github.com 正常），token 无法用于 git push；
需换网络/代理或在有网机器上推送。

### 0.926 阶段 2b：print(0) 哨兵冲突修复 + 回退未知被调者实参编码（615/636）

**修复 1（print/str）**：`pa_nanbox_print_prep` 用返回值 0 作「已处理」哨兵，而 0 本身是
None/False/整数 0 的合法值 → `print(0)`/repr 里的 0 什么都不输出（表现为 `[0,10,20]` 打成
`[, 10, 20]`）。现在 v==0 时先按整数打印掉再返回哨兵。

**修复 2（调用约定）**：0.920 给「被调者签名未知」的实参打 int tag 是 raw-double 路线的遗留；
int-tag-only 路线下裸 int 在 unknown 域仍按 legacy 解码，打 tag 反而让**静态 int 形参**收到
tagged 值（`f: Any` 实际调用 `cbf(n:int)` 时 `float(n)` 算出 -2.9e15）。已回退为只做 float 装箱。

**效果**：nanbox 全量套件 **605 → 615/636**（32 个 OUTPUT DIFF）；`any_callback_float_ret`、
`83_collections`、`106_textwrap` 等恢复正确。

**剩余 32 个分类**：type_tags/isinstance 族约 8（nanbox 关 tag ABI，按设计预期失败，需统一 tag
通道后才通）；stdlib/argparse/tarfile/contextlib/pprint 约 10；json 2；RC/alloc 3；生成器/async 3；
容器 2；object/dynattr 3；misc 1。

### 0.927 阶段 2b：tag 侧信道 INT/BOOL 归一 + `PYADAMAS_NANBOX_TAGS` 实验开关（616/636）

- 运行期 `any_decode_tag` 的 `PA_TAG_INT` / `PA_TAG_BOOL` 分支与 `any_decode_typed('i')`：
  值可能已经是 unknown 域打好的 tagged int，decode 前统一 `pa_nanbox_untag_int` 归一。此前
  两个 tagged 值按裸 64 位做加法会得到 `0xFFF2…` 垃圾（`0xFFF9<<48` 相加进位），
  典型症状：`object` 参数/槽的整数在 tag 通道里算出 -3.94e15。
- 新增实验开关 `PYADAMAS_NANBOX_TAGS=1`：允许 nanbox 模式重新打开 P3 tag ABI（默认仍关）。
  实测 tags-on 612/636、tags-off 616/636；tags-on 修好 `66_genexpr`/`397_big_unknown`/
  `isinstance_dynamic` 等，但引入 `160_gc_scan_narrow`/`247/248/264/282/324/515` 等新差异，
  两条通道尚未统一，暂不作为默认。
- nanbox 全量套件 **616/636**；剩余 31（约 8 个 type_tags 族需先统一 tag 通道，其余为
  stdlib/tarfile/pprint/json/RC/async/容器/object 边界）。

### 0.928 阶段 2b：未知被调者实参去 int tag（618/636）

**症状**：`apply(fn: object, x: object): return fn(x)` 调 `double(n: int)` 时，x 里的 tagged int
被原样传给静态 int 形参，`n * 2` 变成两个 tagged 字的裸加法 → `0xFFF2…`（例：42 打成
-3940649673949142）。

**修复**：新增运行期 `pa_nanbox_untag_value(v)`（tagged int → 裸 int，其它原样）与
`RtFn::AnyUntagValue`；lowering 在「被调者签名未知」且实参静态类型是 unknown 时，先插入这次
去 tag。这样实际被调是静态 int 形参时拿到 legacy 裸 int；无类型形参（unknown 槽）对裸 int 仍按
legacy 解码，语义不变。

**效果**：`258_object_param` 恢复；nanbox 全量套件 **616 → 618/636**（29 个 OUTPUT DIFF）。

### 0.929 阶段 2b：tags 关闭时 isinstance 从值本身推断（620/636）

**改动**：

- 运行期 `pa_any_type_is`：tag 为 `PA_TAG_UNK`（tags 关闭）时不再一律判 false，而是从值本身推断类型：
  tagged int → int、未标记非堆标量 → int、堆 → 按头 kind（CPYFLOAT→float、str/list/dict/big…）；
- lowering：nanbox 模式下 unknown 的 `isinstance` 即使 tags 关闭也走 `pa_any_type_is` 运行期推断；
- `RtFn::AnyTypeIs` 从 i2 修正为通用的 (value, tag, code) 三实参调用（runtime tag 用 0 表示 UNK）；
  codegen 的 tag 特判同步改成读 args[2]；call_rt 归入 i3 组。

**效果**：`397_big_unknown`、`isinstance_neg_branch` 恢复（tags 关闭下 `isinstance(v, int)` 对 big 返回 True，
`isinstance(o, str/int/float)` 动态判定正确）；nanbox 全量 **618 → 620/636**（27 个 OUTPUT DIFF）。
`328_type_tags_*`（显式要求 type-tags 的用例）与 `isinstance_dynamic` 首行仍差异，留待 tag 通道统一。

### 0.930 阶段 2b：尊重显式 type-tags 用例 + 剩余清单（621/636）

- `build.cpp`：nanbox 模式不再覆盖显式 `PYADAMAS_TYPE_TAGS=1`（`# pyadamas: type-tags` 用例），
  只对未显式打开 tag 的程序强制关闭；`codegen.cpp` 的 `tags_enabled` 门控同步放行 type_tags。
- 效果：`331_type_tags_rc`、`397_big_unknown` 恢复；nanbox 全量 **620 → 621/636**。
- 仍失败：`328/329/330`（unknown 形参的 None/bool 没有 tag：调用点按 object 传参时 tag 侧信道
  只带「静态 object=UNK」，运行期只能从值本身推断，None/False 与 0 不可分）、`isinstance_dynamic`
  首行同类、`489_unknown_kind_eq` 的 big 成员比较、以及 stdlib/json/RC/async 族。

### 0.931 阶段 2b 收尾：nanbox 默认表示=legacy，与默认路径对齐（640/7）

**结论**：int-tag 路线（0.922 起）只证明「tagged int 与 legacy 解码可共存」，但它不是通往
全绿的正确表示层——剩余失败集中在 None/False/0 不可分、tag 通道混合、RC/GC 边界。为让
nanbox 基础设施可用且不回归，本轮把表示拆成两种模式：

- **默认（`PYADAMAS_NANBOX=1`）**：unknown 域表示 = legacy（int/指针/float 盒原样），只保留
  nanbox 的编解码接口、`pa_nanbox_print_prep`、isinstance 值推断等**幂等**改动；
- **实验（`PYADAMAS_NANBOX=1 PYADAMAS_NANBOX_INT_TAG=1`）**：int 打 `0xFFF9` tag 的老路线，
  仍可跑（12_lambda/01_basics 等通过），用于后续表示层实验。

**关键修复**：`codegen.cpp` 一处悬空 `if`（0.929 编辑引入）在默认（非 nanbox）模式下把整段
字符串字面量发射吞掉，导致所有带字符串的程序链接失败（`.Lstr` undefined）；已修。

**实测**：

- nanbox 默认模式全量套件：**640 ran ok / 7 OUTPUT DIFF**，与默认路径**完全一致**
  （7 个为既有失败：361/363/364/487/488/503/521）；isinstance_dynamic 也恢复；
- 默认路径（不设 nanbox）：640/7，`checkall --quick` 全 PASS；
- int-tag 实验模式：12_lambda/01_basics 通过，489 等仍差（留作表示层研究）。

**阶段 2b 状态**：基础设施与开关全部就位，默认路径无回归；真正的 float-raw/int-tag 表示切换
（阶段 3 目标）仍需先解决 None/bool 编码与 tag 通道统一，这两点已有完整实验记录（0.929/0.930 回退）。

### 0.932 阶段 2b（int-tag 实验）：unknown 域等式对 tagged/裸 int 归一

**问题**：int-tag 实验模式下，`list[int]` 里的元素是裸 int（静态元素类型），而 `p in xs` 的
`p` 是 unknown 形参、按 tagged int 传入 → `unknown_kind_value_eq` 机器字比较不相等：
`contains(nums, -1)` 返回 0（0 和正数因 0 特例/相同标签碰巧对）。

**修复**：`unknown_kind_value_eq` 在任一侧是 tagged int 时先归一成数值再比（两侧都非堆才按数值
相等，堆指针仍按同一性/内容规则）。int-tag 模式下 `int_in 1 1 0` 恢复正确。

**仍剩**：`big_in`（big 元素与动态 big 字面量的成员比较返回 0，疑似 big→unknown 的 heap 标志/
elem_kind 判定），以及 int-tag 实验模式的其余 26 个差异（与 legacy 对齐后属于表示层未统一的部分）。

**默认路径**：不受影响（`pa_nanbox_int_tag` 默认 0，分支不进入）；`checkall --quick` 全 PASS。

### 0.933 int-tag 实验：encode_int 不 tag 堆值（big 经 int 静态流）

- `pa_any_encode_int` 在对值打 int tag 前先 `pa_unknown_is_heap_slow(v)`：静态类型是 int 的表达式
  运行期可能是 big 对象（`10 ** 20` 经 `int` 静态流），堆值必须原样保留，不能打 int tag。
- 现象：`bigs = [10 ** 20, 1]` 里 big 元素在 int-tag 模式下被当 tagged int，`in` 比较/打印出现
  「big 低位当整数」（7766279631452241920）与 `big_in 0`。
- 仍剩：`big_in` 仍未完全恢复（根因进一步缩到「list[int] 静态类型 + 运行期 big 指针」的容器
  元素转换路径），int-tag 套件仍 620/636；默认路径 checkall --quick 全 PASS。

### 0.934 int-tag 实验：超过 48 位的 int 保持裸值（修 big_in）

**根因**：`10 ** 20` 的静态类型是 int，运行期 `bin.pow` 溢出返回 int64 低位（或静态容器里就是裸
int），而 int-tag 模式的 `pa_any_encode_int` 对超过 48 位的值会**装箱成 tagged big 指针**（0.916
为单测 round-trip 加的）。于是 `x in list[int]` 里「容器元素=裸 int、比较实参=tagged big」失配：
`big_in 0`、`print(bigs[0])` 打出 tagged 指针。

**修复**：`pa_any_encode_int` 超过 48 位时直接返回裸 int（decode 对未标记值仍按 legacy int）；
新增 `pa_nanbox_set_int_tag()` 供单元测试显式打开 int-tag（`nanbox_test` 同步修正）。

**效果**：`489_unknown_kind_eq` 的 `big_in`/`int_in` 全部恢复；int-tag 实验套件 **620 → 621/636**
（剩 26 个：type_tags 族、stdlib/tarfile/pprint、json、RC、async 等）。

**默认路径**：`checkall --quick` 全 PASS；ctest `pyadamas_nanbox` 通过。

### 0.935 int-tag 实验：None/bool 立即数编码（opt-in `PYADAMAS_NANBOX_IMM=1`）

**新增表示**（仅 int-tag + IMM 开关时启用，默认关闭）：

- None → `0xFFFA<<48 | 0`，False → `...|1`，True → `...|2`（`PA_NANBOX_IMM_TAG`）；
- 生产端：lowering 的 `coerce(None/bool→unknown)` 发 `pa_nanbox_encode_none/bool`（`nanbox_imm_` 门控）；
- 消费端：`any_decode` 立即数按 0/0/1 语义进算术域；`pa_nanbox_print_prep`/`repr_any_into`/`pa_str_any`
  打印 None/True/False；`pa_truth_unknown` 按值判真假；`pa_any_type`/`pa_any_type_is` 推断
  NONE/BOOL；`x is None` 在 int-tag+IMM 下走 `pa_any_is_none`（0/立即数/JSONNULL 盒都算 None）。

**实测（`PYADAMAS_NANBOX=1 + INT_TAG=1 + IMM=1`）**：

- 收益：`isinstance_dynamic` 恢复（None/False 与 int 0 可区分），328/329/330 中 None/bool 行改善；
- 回归：`261_is_none_msgs`、`274_tempfile`、`362_tarfile_disk`、`403_decimal`、`518_stdlib_b` —— 运行期仍有
  大量「unknown 参数 == 0 表示 None」的哨兵（optional/default/容器缺省/文件协议），None 变立即数后失配；
- 因此该模式**默认关闭**（`PYADAMAS_NANBOX_IMM` 未设时 encode_none/bool 返回 legacy 值、lowering 不发
  立即数编码），int-tag 套件保持 **621/636 无回归**，默认路径 `checkall --quick` 全 PASS。

**下一步**：成对审计所有 `!v`/`==0` 的 unknown→None 哨兵（optional 守卫、默认参数、dict.get 缺省、
文件/临时文件协议等），完成后可把 IMM 设为 int-tag 模式默认。

### 0.936 int-tag 实验：JSON/CPython 桥的 tagged int 归一（624/636）

**问题**：int-tag 实验模式下，unknown 域里的 tagged int（0xFFF9…）直接进入 JSON 序列化/CPython
桥的「unknown 标量」路径，被当裸整数写出：`json.dumps({"n": 3})` → `{"n": -1970324836974589}`，
`cjson.dumps({"a": 1,...})` 同样；`205_dict_scalar_destroy`、`538_copy_accept` 同类。

**修复**：

- `rt_json.c` 的 `jb_any_value`（动态 JSON 序列化）：先归一 tagged int，立即数 None/True/False
  分别写 `null`/`true`/`false`；
- `rt_cpy.c` 的 `cpy_marshal_dyn`（CPython 桥 unknown 实参 marshalling）：同样归一 tagged int/立即数。

**效果**：int-tag 实验套件 **621 → 624/636**；`208_cpy_json`、`517_json_dynamic`、`520_alloc_churn` 恢复。
剩余 23：type_tags 族 4（328/329/330/331）、stdlib/tarfile/pprint 8、RC/容器 4、async/gen 3、
140/334/dyn_attr/isinstance_dynamic 等。

**默认路径**：不受影响（tagged int 只存在于 INT_TAG 模式）；`checkall --quick` 全 PASS。

### 0.937 int-tag 实验：增量赋值（AugAssign）的 tagged 归一（625/636）

**根因**：`s += d[0] + d[1]` 这类语句里，`s` 的类型被 typecheck 放宽成 unknown（因为 RHS 是 unknown），
lowering 的通用尾部直接发 `IrOp::Bin`（机器字加），RHS 的 tagged int 被当裸 int 加：
`0xFFF9<<48` 相加产生 `0xFFF2…` 垃圾（205 的 209600 → -3.94e18）。

**修复**（`lower/stmt_assign.cpp`）：

- unknown 目标的增量赋值走 `pa_any_arith` 动态算术（与 expr_ops 的 unknown 二元运算同口径），
  仅在 int-tag 实验模式启用（`nanbox_int_tag_`），默认路径 IR 逐字不变；
- 数值目标的增量赋值在发 `IrOp::Bin` 前把两侧 `coerce` 到目标类型（unknown→int 在 int-tag 下解码）。

**效果**：int-tag 实验套件 **624 → 625/636**；`205_dict_scalar_destroy` 恢复；
`206_list_store_kind`、`538_copy_accept`、`140_stdlib_batch` 仍差（各自独立根因）。

**默认路径**：`checkall --quick` 全 PASS（suite 199-0、difftest 137-0、check_size/win64/avx512/mn_skeleton）。

### 0.938 int-tag 实验：容器 repr（CPython 桥打印路径）的 tagged 归一（627/636）

**根因**：`print([1, [2,3]])` 这类 unknown 容器走 `pa_print_cpy_value → cpy_repr`，其中 unknown
标量直接 `cb_i64(v)` 打裸字；int-tag 模式下元素是 tagged int（或 None/bool 立即数），于是
`[1, [2,3]]` 打成 `[-1970324836974591, [2, 3]]`（538_copy_accept 等）。

**修复**：`cpy_repr` 入口先归一——tagged int → 裸 int；立即数 None/True/False 分别打
`None`/`True`/`False`（动态容器 repr 与 CPython 口径一致）。

**效果**：int-tag 实验套件 **625 → 627/636**；`538_copy_accept` 等恢复。
剩余 20：type_tags 族 4、stdlib/tarfile/pprint 7、async/gen 3、容器 1（206）、66_genexpr、
dyn_attr、isinstance_dynamic、487/488/521 等。

**默认路径**：`checkall --quick` 全 PASS。

### 0.939 int-tag 实验：typed 容器读出的 tagged 归一（628/636）

**根因**：`h: list = [...]` 是 `list[unknown]`（元素存 tagged int），随后被传给 `list[int]`
形参（无类型参数的静态推断/原生签名），callee 按下标读 `list[int]` 直接取裸字 → tagged 泄漏
（140_stdlib_batch 的 `heapq.heappop` 打出 -1970324836974591）。

**修复**（`lower/expr_container.cpp`，仅 int-tag 模式，默认 IR 不变）：

- 通用下标读取：结果静态类型是 int/bool 时，读出后 `pa_nanbox_untag_value` 归一；
- `seq_elem_at`（for/元组展开等借用读）同样归一；
- `dict[K, int]` 的 DictGet 结果同样归一。

**效果**：int-tag 实验套件 **627 → 628/636**；`140_stdlib_batch` 恢复。
剩余 19 中 **7 个是默认路径既有失败**（361/363/364/487/488/503/521，与 int-tag 无关），
int-tag 特有剩 **12**：122/128/206/328/329/330/331/334/372/66/dyn_attr/isinstance_dynamic。

**默认路径**：`checkall --quick` 全 PASS。

### 0.940 int-tag 实验：u64 保持裸字（334 恢复，629/636）

**根因**：`u64` 的值域超出 48 位 tag，且负数半边（如 `0xFFFF…FE` 当 int64 是 -2）会被
`pa_any_encode_int` 当成可 tag 的小整数，打上 tag 后打印成 `0xFFF9FFFF…`
（334 的 18446744073709551614 → 18445055223849287678）。

**修复**：`coerce(u64→unknown)` 不 tag，直接保持裸字（legacy 表示）。

**效果**：int-tag 实验套件 **628 → 629/636**；`334_fixed_int_io_unknown` 恢复。

**默认路径**：`checkall --quick` 全 PASS。

### 0.941 int-tag 实验：tag 通道与 int-tag 共存（637/647，仅剩 3 个特有差异）

**两个根因一起修**：

1. **tag 通道强制关闭**（0.931 的 `tags_enabled=false` 门控）让 328–331 在 int-tag 模式下永远拿不到
   类型标签。移除该门控后，显式要求 type-tags 的程序在 int-tag 模式下也能启用 tag 通道
   （未请求的程序 tags 仍关，`(void)nanbox_compile_mode()` 保留符号引用）；
2. **typed 打印/字符串化路径不归一 tagged int**：开启 tag 通道后 tuple/list/struct/Namespace
   等 typed 打印改走 tag 路径，`pa_print_i64` / `pa_str_from_i64` / `repr_any_tag_into` 直接按
   裸 int 格式化 tagged 字（247/248/324/515/250 的 `-1970324836974591` 类输出）。
   三处在打印前先 `pa_nanbox_untag_int`（仅 int-tag 模式生效）。

**效果**：int-tag 实验套件 **629 → 637/647**（636 个用例 + 11 个新增）。
328/329/330/331、247、248、324、515、250、66、dyn_attr、isinstance_dynamic、334、372 全部恢复；
剩余 10 个差异里 **7 个是默认路径既有失败**（361/363/364/487/488/503/521），
int-tag 特有只剩 **3 个**：122/128/206（async 生成器帧 / 类型检查-运行时表示不一致）。

**默认路径**：`checkall --quick` 全 PASS；nanbox 默认模式不受影响（门控只在 int-tag 下生效）。

### 0.942 int-tag 实验：`yield` 表达式（send 值）归一（638/647）

**根因**：`Generator[Y, S, R]` 把 `x = yield ...` 的 x 静态类型收窄成 int，但 `GenSent` 返回的是
unknown 字；send 值可能带 int tag，赋值后按 int 使用就是 tagged 裸算（128 的 15 → -3940…169）。

**修复**：`lower_yield` 在 yield 表达式静态类型是 int/bool 时，把 `GenSent` 结果先
`pa_nanbox_untag_value`（仅 int-tag 模式，默认 IR 不变）。

**效果**：int-tag 实验套件 **637 → 638/647**；`128_send_type` 恢复。
剩余 9 个差异：**7 个默认既有失败**（361/363/364/487/488/503/521）+ **2 个 int-tag 特有**：
122（生成器异常/close 语义）、206（typecheck 静态 list[str] 与运行期原地追加 int 的表示不一致）。

**默认路径**：`checkall --quick` 全 PASS（首次 avx512_vect 因 perf 噪声误报，复跑通过）。

### 0.943 int-tag 实验：unknown→int 宽松解码 → 与默认路径完全对齐（640/7）

**根因**：0.922 起 `coerce(unknown→int)` 走严格的 `pa_any_to_i64`（会做类型检查）。但 PyAdamas
既有代码里有大量「静态推断成 int、运行期实为别的值」的路径（206：`app(l: list[object], v)` 的
`v` 被后续调用推断成 int，`app(x3, "s")` 在 legacy 下直通不报错），严格解码直接抛
`TypeError: int() argument must be a number, not str`。

**修复**：新增 `pa_nanbox_int_lenient`（只把 tagged int 去 tag，其它值原样透传），`coerce` 的
unknown→int/bool 分支改用它；严格 `pa_any_to_i64` 仍保留给 `int(x)` 等显式内置转换。
这既保住 int-tag 的解码收益，又完全复刻 legacy「裸机器字直通」语义。

**效果（里程碑）**：int-tag 实验套件 **638 → 640/647**，剩余 7 个差异与**默认路径完全相同的既有失败**
（361/363/364/487/488/503/521）——**int-tag 实验模式与默认路径达成完全对齐**。
122_gen_throw、206_list_store_kind 恢复。

**默认路径**：`checkall --quick` 全 PASS（宽松解码只在 `PYADAMAS_NANBOX_INT_TAG` 下发射）。

### 0.944 int-tag 阶段性收益评估（2026-12-01）

**口径**：`taskset -c 24` 绑核；每模式 15 轮、每轮连跑 3 次取最小值再取 min；`-O2`、
每种模式独立 `PYADAMAS_CACHE_DIR`；对照二进制用同源重建。
**基线校验**：legacy 与 `PYADAMAS_NANBOX=1` 的同一程序产物**逐字节相同**（`cmp` 通过），
因此 nanbox 默认模式的所有差异都是测量噪声（实测 ±3%）。

**bench/unknown（Any 路径专测）**：

| 用例 | legacy | nanbox | int-tag |
| --- | --- | --- | --- |
| u1_hetero_list | 60.0 ms | +0.3% | **-5.4%** |
| u2_hetero_dict | 138.0 ms | -0.2% | +5.0% |
| u3_unknown_arith | 37.7 ms | -0.5% | **+47.1%** |
| u4_call_tag | 59.9 ms | -1.2% | **+30.5%** |
| u5_dict_multiuse | 74.6 ms | +3.0% | **+92.0%** |

**bench/realistic（9 轮取 min）**：

| 用例 | legacy | nanbox | int-tag |
| --- | --- | --- | --- |
| dict_wordfreq | 243 ms | +4.5% | +0.4% |
| obj_dispatch | 354 ms | -2.9% | -1.2% |
| queue_sim | 206 ms | +1.4% | **+49.6%** |
| rec_memo | 248 ms | -0.9% | +3.0% |
| sort_struct | 372 ms | +2.9% | +3.6% |
| str_build | 142 ms | +1.0% | +2.8% |

**结论**：

- nanbox 默认模式（legacy 表示 + 幂等编解码基础设施）**零开销**，产物与默认路径逐字节相同；
- int-tag 实验在 Any 密集负载上为**净负收益**（+5% ~ +92%），`perf` 显示热点在生成代码里的
  unknown↔int 边界调用（`pa_nanbox_int_lenient`/`pa_any_encode_int`）；
- 根本原因：legacy 的「裸字直通」是零成本，而 int-tag 在每个 unknown↔int 边界都要付一次
  调用/分支；int-tag 设计的收益本来要靠**阶段 3**（float-raw、删除 CPYFLOAT 盒与 TLS 协议）
  才能兑现，当前阶段尚未走到；
- **决策**：int-tag 维持 **opt-in 实验模式**（`PYADAMAS_NANBOX=1 PYADAMAS_NANBOX_INT_TAG=1`），
  默认路径保持 legacy。0.914–0.943 的编解码基础设施、全量对齐验证与设计文档保留，作为
  阶段 3 的起点。

### 0.945 int-tag 优化：unknown↔int/堆 边界行内化

**做法**：把 int-tag 模式下三个高频边界入口从「call 运行时」改成行内指令序列，慢路径仍落回
原函数（语义逐条对齐）：

- `AnyEncodeHeap` → 恒等（堆指针在 unknown 域就是裸指针，纯 mov）；
- `AnyUntagValue` / `AnyIntLenient` → `shrq $48` 比较 `0xFFF9` + `shlq/sarq $16` 符号扩展；
- `AnyEncodeInt` → 0 保持 0、开关检查、**负数与 <2^44 的正数**走快路径直接打 tag（这
  两类值域不可能是指针），其它（含堆指针/超 48 位）落回 `pa_any_encode_int`。
  第一版快路径对「数值上落在 48 位内的高位指针」误打 tag（206/122 把字符串指针打成数字），
  改用上述值域门槛后全量对齐。

**效果（int-tag，legacy 为基线）**：

| 用例 | 优化前 | 优化后 |
| --- | --- | --- |
| u1_hetero_list | −5.4% | **−12.1%** |
| u2_hetero_dict | +5.0% | +2.5% |
| u3_unknown_arith | +47.1% | +47.1%（热点在 pa_any_arith 内部，非边界调用） |
| u4_call_tag | +30.5% | +28.8% |
| u5_dict_multiuse | +92.0% | +79.8% |
| queue_sim | +49.6% | **+35.5%** |
| 其余 realistic | +0% ~ +4% | −0.2% ~ +2.6% |

**结论**：行内化把边界调用开销削掉一半以上（u1、queue_sim 明显），但 int-tag 仍是净负；
剩余热点在 `pa_any_arith` 的 tag 解算与 dict/RC 路径，属表示层固有成本。**维持 opt-in**，
默认路径保持 legacy；行内化代码保留（仅在 int-tag 模式发射，默认产物逐字节不变）。

**验证**：int-tag 套件 **640/647**（与默认同 7 个既有失败）；`checkall --quick` 全 PASS。

### 0.946 int-tag 优化：`pa_any_arith` 整数快路径

**做法**：`pa_any_arith` 入口加整数快路径——`op ∈ {ADD,SUB,MUL}` 且两个操作数都是
「int-like」（0 或 tagged int）时跳过 `AnyVal` 解码/类型分派，直接算 64 位结果再 `pa_any_encode_int`；
其余（float 盒/str/big/除法）走原路径。默认模式开关为假，只多一次可预测分支。

**效果（int-tag vs legacy）**：u2 +2.5%→+1.8%、u4 +28.8%→+27.8%、u5 +79.8%→+76.8%、
u3 +47.1%→+46.3% —— 收益很小。

**原因（perf 实测）**：u3/u5 是 **int 与 boxed float 混跑**（`xs = [1, 2.5, 3, 4.5, 7]`），
热点在 `CPYFLOAT` 装箱分配（`rc_alloc_core`/`malloc` 合计 >25%）与 float 分派，不在整数路径。
这从数据上印证：int-tag 的收益瓶颈是**浮点盒**，必须由阶段 3（float-raw + 删 CPYFLOAT/TLS 协议）
解决，整数边界优化已接近上限。

**验证**：int-tag 套件 **640/647**（与默认同 7 个既有失败）；`checkall --quick` 全 PASS。

**结论不变**：int-tag 维持 opt-in；后续若要继续提性能，应先做阶段 3 的 float-raw 设计，而不是继续
在整数边界上打补丁。

### 0.947 int-tag 优化：动态 float 结果原地复用输入盒

**做法**：无 tag 通道路径（默认 / int-tag 实验）在 `pa_any_arith_raw` 的浮点结果分支加
`any_reuse_float_box_untagged`：若某个输入操作数是 `CPYFLOAT` 盒且 `rc == 1`（只被当前槽
持有），原地改写它的 payload 并 `rc = 2` 复用，省一次 `rc_alloc` + `rc_dec`。判定与 tag 通道的
`any_reuse_float_box` 同口径（统计模式/GC 清扫期禁用）。

**效果（int-tag vs legacy）**：u3_unknown_arith +46.3%→+43.5%、u2 +1.8%→−0.7%、
u4 +27.8%→+28.2%、u5 +76.8%→+77.5%、u1 −9.9%→−11.8%。

**限制**：累计循环里旧值常被临时栈/缓存多持有一个引用（`rc != 1`），复用命中率有限，
所以收益只有 2~3 个百分点。真正消掉浮点盒开销需要**阶段 3 float-raw**：unknown 域 float 直接
存裸 double 位模式——这要求同时把**全部堆指针与全部 int 都打 tag**（否则裸 double 与裸 int/指针
无法区分），属于跨 runtime/lowering/GC-RC/JSON-CPY 桥的统一表示切换，不适合作为局部补丁。

**验证**：int-tag 套件 **640/647**、`checkall --quick` 全 PASS。

### 0.948 阶段 3a-1（第一步）：unknown 域的 big 打指针 tag

**目标**：为 float-raw 铺路——「全部 int 打 tag」的第一步。当前 unknown 域的 int 有三种来源：
小整数（已打 `0xFFF9`）、int64 回绕值的裸字、真正的 big 堆对象（裸指针）。本步把**真正的 big**
统一成 `0xFFF8 | 指针`，与其它值区分开，decode/比较/打印/json/cpy 全链路都能识别。

**改动**：

- `pa_any_encode_int`：堆值里只对 `BIGINT` 打指针 tag（其它堆值经 int 静态流的 legacy 直通保持原样，
  206 的 str 直通依赖这一点）；裸 int64（如 `10 ** 20` 经 int64 回绕）保持裸值，静态容器里同类
  元素就是裸 int64（489 的 `big_in` 归一比较依赖它）；
- 消费方补 untag：`any_type_from_heap`、`any_unknown_eq`、`pa_truth_unknown`、
  `unknown_kind_value_eq`、`cpy_repr`/`cpy_marshal_dyn`、`json_classify`（`gc_mark`/RC 早已支持）。

**验证**：int-tag 套件 **640/647**（仅剩 7 个默认既有失败）；`checkall --quick` 全 PASS；
默认/nanbox 模式不受影响（`pa_nanbox_int_tag` 门控）。

**说明**：这一步本身不提性能，只是把 big 的表示统一；真正的收益要等「指针全打 tag + float 裸
位模式」完成。剩余工作：全堆指针 tag（GC/探针/容器 hint/桥接层）、float 裸位模式与 0.0/NaN 兜底。

### 0.949 阶段 3a-2：unknown 域的堆指针全部打 tag

**改动**：

- `pa_any_encode_heap`：int-tag 模式下所有堆指针 → `0xFFF8 | 指针`（legacy 模式不变）；
- `any_decode_typed`：入口先 untag（desc 已知为 str/big/heap 时传进来的也可能是 tagged）；
- `pa_rc_temp_unknown`：先 untag 再入临时栈（`rc_inc/dec_unknown`、`gc_mark` 之前已支持）。

**为什么现在能成**：0.938–0.948 已经把消费链路补齐——print/repr/str 的 PTR_TAG 分支、
`unknown_kind_value_eq`/`any_unknown_eq`/`pa_truth_unknown`/`any_type_from_heap` 的 untag、
JSON/CPY 桥的 untag、`gc_mark`/RC unknown 入口的 untag。这一步只是把生产端切过来。

**验证**：int-tag 套件 **640/647**（仍只有 7 个默认既有失败）；`checkall --quick` 全 PASS；
默认/nanbox 模式不受影响。

**意义**：至此 int-tag 实验模式的 unknown 域里，**int、big、堆指针、None/bool（IMM 模式）、
0 全部有明确 tag 或立即数**——「未标记字」只剩裸 int64（静态 int 流的回绕值）。这为 float-raw
（未标记字 = 裸 double）扫清了最后一个表示层障碍：只需把这些裸 int64 装箱并补一条
big↔裸 int 的数值比较，就能把 float 切到裸位模式。

### 0.950 阶段 3a-3（float-raw）尝试：被「容器重解释」阻塞，回退

**本轮做了什么（未提交，已回退）**：

- 全部 int 打 tag：超 48 位裸 int64 装箱成 big（`0xFFF8|指针`），未知域等式补
  「big 盒 ↔ 裸 int64 按数值比较」（489 的 `big_in` 依赖它）；
- `encode_f64` 改成裸 double 位模式（仅 `0.0` 与 NaN/-inf 装箱），`any_decode` 未标记字→double；
- 同步改 print/repr/str/cpy/json/类型推断/算术结果编码。

**结果**：247/248、140（`[1,3] [9,5]` 打成 `[5e-324, 1.5e-323]`）、334、487/488 成片回归。

**根因（关键结论）**：PyAdamas 允许把**静态 `list[int]` 直接当 `list[unknown]` 形参传递**
（不转换、零拷贝），容器里躺着的是**裸 int64**；一旦「未标记字 = double」，这些裸 int 全被误读。
要让 float-raw 成立，必须让所有进入 unknown 域的值都经过编码器——也就是容器重解释
（`list[int]` → `list[unknown]`）时逐元素编码；但那会改变别名/原地修改语义（拷贝 vs 共享），
是**语义级改动**，不是表示层补丁。因此 float-raw 应作为独立阶段，先做「容器视图的元素编码语义」
设计决策（拷贝 / 延迟解码 / 类型擦除容器三选一），再启用裸 double 表示。

## 8. 当前状态与后续（2026-12-06，0.950 树）

- **默认路径**：`checkall --quick` 全 PASS；全量 **640 ran ok / 7 个既有失败**
  （361/363/364/487/488/503/521），与 nanbox 默认模式逐字节一致（产物相同、零开销）；
- **int-tag 实验**（`PYADAMAS_NANBOX=1 PYADAMAS_NANBOX_INT_TAG=1`）：全量 **640/7**，与默认路径完全对齐；
- **int-tag 性能**（taskset 绑核、min-of-11，legacy 为基线）：u1 −11.1%、u2 +0.2%、u3 +44.5%、
  u4 +28.9%、u5 +77.1%；realistic：dict_wordfreq +0.5%、obj_dispatch −0.1%、queue_sim +37.4%、
  rec_memo +0.7%、sort_struct −0.1%、str_build +2.3% —— 仍为净负，**维持 opt-in**；
- **下一步**：① 容器重解释的元素编码语义决策（float-raw 的前置）；② 决策后实现裸 double 表示并
  重跑本页 A/B；③ 若收益仍不转正，则 int-tag/float-raw 全部冻结在 opt-in，保留基础设施与本文档。
