# 100 — R46 结果：注解解析面扩展、纯 Python stdlib 模块编译管线、首个 tier C LICM（与 C++ 逐字节对拍 363/363）（2026-12-11）

> 三轨：① **b02ann**——注解解析面全面扩展（15 形态：object/Any、裸容器、typing 别名、Union/Optional/X|Y、Callable、Generator、前向引用、定宽 int、bytearray、导入类型）→ canonical **363/363**、B02 118→**75**；② **stdlibmod**——**纯 Python stdlib 源模块编译管线**（`lower_pymod.py` 905 行，模块表机械生成 + 源码 AST 提取接口 + import.module/extern 全局/间接调用）→ accepted **43→48**；③ **licm1**——首个 **tier C 优化 pass**（`opt_licm.py` 735 行，C++ `licm_function` 移植）→ 与 C++ LICM 单 pass 输出 **363/363 逐字节**、437 条不变量外提、默认路径零回归。

## 0. 闸门

- **T5（--merge --full）全绿**；**stage2 fixed-point PASS 114.5s**（P1==P2、stage2==stage3、行为等价 40/48）。
- stage1 分层 **6/6 ACCEPT**（L0–L5，stage1-full 达成）；canonical **368/368**（379,988 行 asm）；check_size（selfhost ≤1200）通过。
- LICM 默认路径：pa canonical IR/asm 与 stage0 -O0 **363/363 逐字节**零回归。

## 1. 注解解析面扩展（b02ann）

- `lower_ir.py` 的 `ann_ty`/`sup_ty` 全面扩面（stage0 `ir -O0` 类型文本口径逐形态实测）：object/Any→unknown、裸 list/dict/tuple/set→带 unknown 容器、typing 别名 List/Dict/Tuple/Set、Optional/Union/`X|Y`、`Callable[[..],R]`→`func(..) -> R`、Generator→`generator[Y]`、前向引用字符串、定宽 u8/i8…i64→int、bytearray→bytes、导入类型（deque/Path/datetime/StringIO/Pattern/Match/Lock/Queue 与模块限定）；未建模类型一律 fail-closed。
- 数据：canonical **363/363**（348 旧例零回归 + 15 新例）；B02 **118→75（−43）**、B01 49→55（+6，掩蔽前移），B02+B01 **167→130**；accepted 仍 43（单补注解形状无法产出 accepted——unknown 值的 RC/动态调用/print/属性面属下游能力域，与 R44 掩蔽分析一致）。
- **发现 2 个既有 asm 发射器 bug**：`dict[str, float]`（IR 逐字节、asm 不逐字节）与 `dict[unknown, unknown]` 形参同类——属 R44 已记的 7 例正确性 bug 面，建议 P0 修。

## 2. 纯 Python stdlib 源模块编译管线（stdlibmod）

- 新增 `selfhost/lower_pymod.py`（905 行，lower 组第 5 段）：模块表由 `modules.cpp` 机械生成；模块接口从**源码 AST 提取**（def 签名/默认值、常量、类名）；`import <mod>` 发 `import.module`（每模块一次）；`<mod>.<常量>` = extern 全局 `load.global`（`pyadamas$<mod>$v$0$g$<member>`）；`<mod>.<fn>(...)` = load.global 函数值 + 间接 call（默认实参/关键字按 stage0 bind_args 求值序）；asm 侧补 import.module/extern 全局/间接调用/GC roots/unknown-index。
- canonical 契约新增简化开关 `PYADAMAS_TYPE_TAGS=0`（P2 tag ABI 未建模），已同步 asm_diff/corpus_gaps/splice 三个 harness 的 `STAGE0_CONTRACT_ENV`。
- 数据：accepted **43→48（+5：543/472/546/552_calendar/100_linalg，全部 IR+asm 逐字节）**；IR 逐字节 38→43、asm 36→41；canonical **353/353**（348+5）。
- 旧 B04 72 例：3 转 accepted、~10 首错推进到 B17（print list/bytes/unknown）；其余为 native 成员表缺口（re/json/net/…）不属本管线。
- fail-closed：模块类实例方法（`hashlib.md5().hexdigest()`）、模块类构造、纯 Python 模块 from-import、vararg 模块函数。

## 3. 首个 tier C pass：LICM（licm1）

- `selfhost/opt_licm.py`（735 行）：C++ `src/opt/loop.cpp` 的 `licm_function`/`hoist_loop` 逐判据移植（支配集/自然循环/preheader 插入 + 堆槽/取址槽/may_raise/多定义安全判据）；`pa_compiler --opt=licm|all`（fold→licm）；`ir_model` pass 注册（顺带修 `ir_block_succs` 对 return 终止块误补 fallthrough）。
- 数据：canonical 363 例中 **73 例命中、437 条不变量外提、89 preheader、77 函数**；每条外提 = 循环体每轮少执行 1 次。IR 行 +0.32%、asm +0.55%（前置块+jump 成本，价值在动态执行不在静态行数）。
- **正确性核心判据**：临时 C++ 门控做单 pass 隔离 oracle（验证后还原、未提交）→ **pa `--opt=licm` IR == C++ LICM 输出 363/363 逐字节**；双实现 363/363、A/B 运行 363/363、二次应用 363/363（idempotent）；默认路径零回归 363/363。
- 硬闸门：stage1 6/6、fixedpoint P1==P2（2,185,768 行）、checkall T0/T4 全绿。
- **工时校准**：实际 **~35 min**（R45 估 3.5–6h 偏保守——隐藏成本在「单 pass 隔离 oracle」而非算法本身）；后续 tier C（rotate/BCE/version_bounds）可复用手法。
- 负结论/边界：无别名分析 → 循环内有调用不搬 load.global，堆槽/取址槽/可能抛异常一律不搬（收益局限纯标量不变量）；C++ -O2 管线中 inline/BCE/旋转未移植，pass 交互未覆盖；pa 产物非性能路径（本 pass 不改变 C++ 产物，无基准性能数字）。

## 4. 仓库状态（R46 收尾，corpus 复测）

- tests/run 739：**accepted 48（IR 逐字节 43、asm 逐字节 41）**；27 桶：B02 75、B04 90（桶重分类导致，非缺口变大）、B03 18、B06 31、B01 55、B05 26、B07 24、B09 12。
- canonical 用例 **368/368** 逐字节；stage1 6/6；stage2 fixed-point PASS。

## 5. 下一步（R47）

1. **P0 正确性**：修 `dict[str,float]` / `dict[unknown,unknown]` 的 asm 不逐字节 bug（accepted 中的 5+2 例风险面，先于扩语料）。
2. **B04 剩余 90**：native 成员表增量（re/json/net/os…）+ 模块类/类方法/from-import 补齐；B06 类体特性（31）、B01 unknown 推断（55）为下一批。
3. **优化器 tier C 扩展**：BCE（边界检查消除）优先（收益确定、有 C++ 单 pass oracle 复用）；随后 inline（性能真正杠杆）。
4. 生产化：每轮复测 accepted + IR 逐字节双数字；tier C/D 按基准命中排序。
