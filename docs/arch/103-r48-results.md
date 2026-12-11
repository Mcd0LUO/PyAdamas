# 103 — R48 结果：P0 批 2（accepted 子集 IR/asm 全逐字节）、B04 模块类第一版（accepted 89）、ILV 预研（nqueens −24~31%）（2026-12-11）

> 三轨：① **p0ir**——accepted 子集 9 例 IR 缺口 + 2 例 asm-only 全修（**74/74 IR+asm 逐字节**）；② **modclass**——B04 模块类第一版（模块类构造/方法表/属性/异常，+15 accepted）；③ **ilv1**——ILV（version_bounds_affine）预研**判定可行**：nqueens 墙钟 **−24~31%**，需 LICM 前置，估 700–900 行 / 2.5–4h。另修复 lead 侧关键工具 bug：stage2 fixed-point L5 指纹不含拆分段（误 cache hit）。

## 0. 闸门（合并后实跑）

- **T5（--merge --full）全绿**；**stage2 fixed-point PASS 123.3s**（P1==P2、stage2==stage3、行为等价 42/48）。
- stage1 分层 **6/6 ACCEPT**；canonical **404/404**（410,170 行 asm）；check_size / split_check 通过。
- corpus：**accepted 89/739（IR 85、asm 85）**——4 例 IR 不逐字节来自 modclass 新 accepted（185/539/541/473，属 stage0 fill-loop 降级/裸 list 注解推断等其它缺口，已记录）。

## 1. P0 批 2：accepted 子集 IR/asm 全逐字节（p0ir）

9 例 IR 缺口 + 2 例 asm-only 全修：
1. **多行表达式行号元数据**：parser 节点补 stage0 token 行号规则 + gen_expr 按节点行改写 cur_line（187/455/236）。
2. **空 list 推导 refinement**：模块级 `= []` 先记 list[unknown]，按 append/insert/extend/已知 list[T] 形参实参/下标写/重绑定证据细化；无证据保持 unknown；print/coerce/asm elem_kind=3 面补齐。
3. **except-as unknown 全局**：模块级 try handler 名入 globals（unknown），出口 `pa_rc_dec_unknown`；模块 main 出口补 release_heap_slots（301/os_path_relpath/unroll_const_range）。
4. **string 池序 / rc 水位**：for-range 循环体有临时堆值时保留 loop_mark+cleanup（str_concat_module）。
5. **PEP 758 不带括号多异常** `except A, B:`（parser 构造 Tuple，负例 fail-closed）。
6. asm-only：`__del__` 槽号 + `pa_has_del_classes` 强符号；常数除数 wide-pow2（2^31）物化 vreg 走 andq/sarq 快路径。

数据：corpus accepted **72→74**、**IR/asm 逐字节 74/74**；canonical **394/394**（+7 例 +1 负例）；stage1 6/6；fixedpoint 强制新鲜 PASS 2:11。

## 2. B04 模块类第一版（modclass）

- 新增 `selfhost/lower_pymodcls.py`（manifest lower 组第 6 段）：数据驱动从模块源码 AST 抽类型（不逐用例特判）。
- 支持：**构造**（queue.Queue/io.StringIO/BytesIO/string.Template/pprint.PrettyPrinter/textwrap.TextWrapper/uuid.UUID/configparser.ConfigParser，含 kwonly/默认实参；extern 符号 `pyadamas$<mod>$v$0$n$<Cls>` + 间接 call + def_heap）；**方法**（vcall 槽按模块内方法名首现序，property 键，含继承方法槽；关键字/默认实参按 stage0 bind_args）；**属性**（注解字段 field.get/set、property getter vcall、str()/repr() 走 vcall）；**异常**（pass-only 模块异常类 raise 按名 pa_[eh_]raise、except 按名 pa_exc_matches）；顺带修模块函数 float/bytes 默认值、vcall 出参区 outgoing_bytes、unknown 域 RC、ctor extern 全局 GC 根。
- 数据：accepted **72→87（+15）**、IR 63→74、asm 61→72；B04 77→49；canonical **397/397**（+10 新例全逐字节）。
- 受阻/未做：threading.Lock/weakref.ref（无返回注解，需 stage0 返回类型推断）；argparse *args；tempfile from-import typing+cimport；csv/io 迭代（B16）；queue Queue issubclass（B13）；configparser 剩余（多实参异常构造/print(dict)/SectionProxy）。

## 3. ILV（version_bounds_affine）预研（ilv1，未实现 pass）

- **结论：可行（非判负），但必须 LICM 前置，命中面窄**。
- 命中：ILV 单独 canonical **0/387**、bench 0/12（off/基址在体内）；**LICM→ILV** 增量 canonical 0/387、bench **1/12（nqueens）**、tests/run 1/739（微秒级）。
- 收益（canonical -O0 简化开关 A/B，stdout+rc 先验一致）：**nqueens N=12 −24%~−31%**（min 0.2154→0.1589 / 0.2161→0.1492；med −23.9%~−25.7%）；LICM→BCE 链上 −26.6%（BCE 不抵消）。
- 形态：nqueens.place 单循环 6 候选（3 读+3 写）→ unchecked；1 guard + 19 检查块 + 9 克隆块；IR +57%、asm +30%。
- 框架评估：复用 LICM cfg/dom/find_loops（~200 行）+ BCE shape_inert/loop_op_safe（~120 行）；新增分析/守卫/克隆块手术 ~570 行 ⇒ `opt_ilv.py` **700–900 行、2.5–4h**；门控 `--opt=ilv`=LICM→ILV（与 oracle `li` 逐字节对拍）、`--opt=all` 在 bce 前插 ilv。
- oracle：受控链单 pass —— pa `opt_licm_text` == C++ LICM 单 pass **398/398 逐字节**（1 skip：binary_trees mov 既有缺口）。风险：C++ fold_all 与 pa opt_fold 仅 240/389 逐字节（nv 口径差），故不做 fold→licm→ilv 全链 oracle；vreg 顺序/检查去重键是逐字节主风险。

## 4. Lead 修复：stage2 fixed-point L5 指纹 bug（关键）

- **Bug**（p0ir 发现）：`bootstrap_fixedpoint2.sh` 的 `l5_source_fingerprint` 只哈希 R39 前的文件名列表，不含 lower_mod/lower_op/parser_parse 等拆分段 → 改这些文件后 `--fixedpoint` **错误 cache hit**（0.8s 复用旧 verified，闸门静默假绿）。
- 修复：指纹改为从 `selfhost_manifest.COMPILER_GROUPS` **全量枚举 L5 输入段** + manifest/splice 自身；schema 升 `r48-fixedpoint-2`。实测：同指纹缓存命中 0.99s、真冷跑 114.96s 全 PASS。
- 教训：任何「拼接/文件列表」类指纹必须以 manifest 为唯一来源，否则拆段演进会静默破坏闸门可信度。

## 5. 下一步（R49）

1. **实现 opt_ilv**（2.5–4h）：第一闸门 pa `--opt=ilv` vs oracle `li` 逐字节（canonical+nqueens+295_intloop_thread）；收益 nqueens −24~31%。
2. **P0 收口**：modclass 新 accepted 的 4 例 IR 不逐字节（fill-loop/裸 list 注解推断）；以及 threading.Lock/weakref 的返回类型推断（stage0 推断口径）。
3. **模块类收尾**：csv/io 迭代、queue issubclass、configparser 剩余；from-import 纯 Python 模块。
4. **性能主线**：ILV 之后 slot forwarding（1.5–2h，面更宽）→ inline（最大杠杆），按 12 基准命中排序。
