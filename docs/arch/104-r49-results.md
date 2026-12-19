# 104 — R49 结果：accepted 89→116、IR/asm 115/115；tier C ILV（oracle 404/404 逐字节，nqueens −26.5%）；模块类收尾（2026-12-12）

> 三轨：① **ilv3**——第三个 tier C pass **ILV**（`opt_ilv.py` 1183 行，守卫+unchecked 克隆）落地：oracle **404/404 逐字节**、nqueens A/B **min −26.5% / med −24.7%**，但命中面窄（bench 1/12、corpus 1/739、canonical 0）→ 判不默认，作为 inline 前置机器固化；② **p0ir3**——P0 批 3：4 例缺口全修 + 模块类返回类型推断，accepted 子集 **IR/asm 91/91 全逐字节**；③ **modclass3**——B04 模块类收尾（from-import 纯 Python 模块/嵌套容器与 dict 打印/issubclass/print sep-end-flush/模块级 for 推断），**accepted +26**。

## 0. 闸门（合并后实跑）

- **T5（--merge --full）全绿**；**stage2 fixed-point PASS 130.8s**（P1==P2、stage2==stage3、行为等价 43/48）。
- stage1 分层 **6/6 ACCEPT**（stage1-full 达成）；canonical **404/404**（410,170 行 asm）；ILV 检查零回归 404/404；check_size / split_check 通过。
- corpus：**accepted 116/739（IR 115、asm 115）**——仅 `140_stdlib_batch` 一例 IR 不逐字节（裸 list 注解签名口径，与 185/473/539/541 同类既有缺口）。

## 1. tier C ILV 落地（ilv3）

- `selfhost/opt_ilv.py`（1183 行）：C++ `version_bounds_affine_loop` 默认旧守卫路径 + 驱动逐条移植；复用 opt_bce 的 cfg/dom/loop_op_safe/shape_inert 分析；新增头块/IV/仿射分析、守卫发射、克隆/块手术、vreg/符号维护。门控 `--opt=ilv`=LICM→ILV、`--opt=all`=fold→licm→ilv→bce；默认零调用。
- 集成：manifest opt 组；opt_fold dispatch/管线/报告；`pa_compiler --opt=ilv`；ir_model 注册 `index.set.unchecked`；asm 侧 `gen_index_set_unchecked` 裸 store 快路径。**修正 R47 opt_bce shape_inert 判据 bug**：IndexStore 的 `uses[0]→uses[2]`（R47 误把基址当写入值 → 带 index.set 的函数全判非 inert → ILV/BCE 过度保守、nqueens 不命中）。
- **oracle 对拍**：fresh 受控链（C++ LICM→ILV，`t` 模式修正 C++ 内存态幽灵 vreg：nqueens f1 105 vs 文本 103）→ pa `--opt=ilv` 的 IR **404/404 逐字节**；bench nqueens 亦逐字节。
- **默认路径零回归**：pa canonical 无 --opt 的 IR+asm vs stage0 -O0 **404/404 逐字节**；双实现 404/404；`--opt=all` 双实现+运行 A/B 404/404。
- **命中面**：canonical 0/404；bench **1/12（nqueens）**（IR 294→463 行，19 check 块/9 克隆块）；tests/run 1/739（295_intloop_thread，微秒级）。
- **nqueens A/B**（ABBA，7–11 轮）：min 0.2029→0.1491（**−26.5%**），med −24.7~−24.8%；stdout+rc 一致。
- 判定：oracle 可移植性成立、单基准收益显著，但命中面 1/12+1/739 ⇒ **不默认/不进生产主路径**；守卫+克隆+块手术机器作为 inline 前置；后续投入优先级 **inline > ILV 扩展**。
- 风险：ext（PYADAMAS_BCE）/GUARD_SPEC 未移植（C++ 默认关，oracle 口径外）；binary_trees 缺 `mov` 既有 IR 模型缺口（--opt fail-closed）。

## 2. P0 批 3（p0ir3）

- 4 例 IR 缺口全修：185_fnmatch、539_fnmatch_accept、541_heapq_accept、473_string_template_opt（`is`/`is not` → mov/折叠、while append 填充惯用法 → 新增 `lower_fill.py`、裸 list 注解接口口径 list[unknown]+反向 coerce）。
- **模块类方法返回类型推断**：`join(rets)` 推断 + `__init__` 隐式字段类型（仅推断不改布局）+ 实例调用 `r()` vcall + `del Name`（load→store 0→rc_dec）→ weakref_basic / del_nested_block_scope 进 accepted。
- 工具修复：`selfhost_corpus_report` ENV 漏项（此前全量 accepted 误报 IR-DIFF）。
- 数据：corpus accepted **89→91**、**IR/asm 逐字节 91/91（accepted 子集全逐字节）**；canonical 404/404 零回归；stage1 6/6；fixedpoint PASS 116.5s。
- 判负：`threading_lock` 仍 fail-closed——返回推断已生效（错误推进到 “statement kind WITH”），剩余缺口是 **With 语句降级**（pa 无 with；stage0 lower_with ~460 行/异常 handler 帧），P0 时间盒内判负保留 fail-closed。

## 3. B04 模块类收尾（modclass3，6 commits）

- from-import 纯 Python 模块成员（函数/常量/类绑定：全局槽、extern load+rc、类编译期别名+ctor extern）；嵌套容器 print（list/tuple 递归、None/bytes）；模块类注解（io.StringIO/from io import StringIO）；模块级 for 元素推断（list[list[str]]/list[dict]…）+ 模块级 try 全局推断；容器 unknown 洞 coerce；`issubclass` 模块类继承链常量折叠；`str(unknown)`/`repr(unknown)`；print `sep=/end=/flush=`；`print(dict[K,V])`（pa_dict_keys/values + print_each + pa_repr_dict_any）；`module_has_unknown_vreg` 补 stage0 registry_rtfn 子集。
- 拆分：lower_op/lower_mod 拆出 `lower_print.py`/`lower_op_method.py`/`lower_mod2.py`（全部 ≤1200 行）；manifest lower 组 15 段。
- 数据：accepted **89→115（+26）**、IR 85→110、asm 85→110（25/26 新 accepted 全逐字节）；canonical 404/404 零回归；stage1 6/6；fixedpoint PASS（P1==P2 2,406,550 行）。
- 负结论（fail-closed）：模块类迭代（`for line in io.StringIO`、weakref WeakSet）受阻——自举 lower/asm 未建模 legacy **setjmp** 异常路径（pa_handler_push/setjmp/pa_handler_leave + stage0 regalloc setjmp 区限制），M–XL；多实参异常构造/raise（configparser 391/254）同因；253/390_configparser 需用户类继承模块类（B05）；argparse.add_argument 需模块类方法返回推断；274_tempfile 属 from-import typing+cimport。

## 4. 仓库状态

- canonical **404/404** 逐字节；stage1 6/6；stage2 fixed-point PASS；selfhost 全部 ≤1200（lower 15 段、总 31 文件）。
- corpus：**accepted 116/739（IR 115、asm 115）**。
- 语言覆盖轨迹：38（R45）→43→48→72→89→**116**（R49）。

## 5. 下一步（R50）

1. **inline（最大杠杆）**：C++ inline pass 移植，复用 tier C 机器（cfg/dom/loop/克隆）；先做单 pass oracle 可行性（按 LICM/ILV 范式，预期 700–1000 行 / 3–5h）。
2. **模块类迭代/setjmp**：legacy setjmp 异常路径建模（M–XL）解锁 StringIO/WeakSet 迭代与多实参 raise。
3. **P0 收口**：140_stdlib_batch IR 不逐字节；With 语句降级（threading.Lock）。
4. 生产化：B05 继承/类体（26+31）、B07 async（24）、B09 闭包（12）等桶按路线图推进。
