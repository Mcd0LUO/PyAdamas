# 105 — R50 结果：With 语句/legacy setjmp/for 类迭代落地（canonical 410/410、accepted 129）；tier C inline（oracle 404/404）（2026-12-12）

> 三轨：① **with1**——**With 语句降级**（`lower_with.py`：`__enter__`/`__exit__` 正常 + setjmp 异常路径 + 早退清理）+ 140 typed literal → 线程锁/StringIO/文件/自定义 ctx 全部逐字节；② **setjmp1**——**legacy setjmp 异常路径原语**（IR op setjmp + asm 发射 + handler 运行时 + regalloc handler-hazard）+ 多实参 raise + **for 类迭代协议** + unknown 域算术/比较/iter/next/len/in → canonical 410/410、accepted 129；③ **inline1**——第四个 tier C pass **inline**（1185 行，C++ `src/opt/inline.cpp` 移植）：受控链 oracle **404/404 逐字节**、命中 canonical 236/404（649 内联点、call 净 −587）。

## 0. 闸门（合并后实跑）

- **T5（--merge --full）全绿**；**stage2 fixed-point PASS 140.7s**（P1==P2、stage2==stage3、行为等价 43/48）。
- stage1 分层 **6/6 ACCEPT**（stage1-full 达成）；canonical **410/410**（418,945 行 asm）；check_size/split_check 通过。
- corpus（tests/run 745）：**accepted 129/745（IR 逐字节 129、asm 128）**；唯一 asm 差 = `iter_protocol`（P3 type_tags ABI 未建模）。

## 1. With 语句降级（with1）

- 新增 `selfhost/lower_with.py`（243 行）：管理器临时槽 + `__enter__` vcall + handler_push/setjmp/branch + with.body/land/end；正常路径 leave + `__exit__(None×n)`；landing pad `pa_exc_type_name/message` + `__exit__` + suppress(`pa_exc_clear`)/rethrow(`pa_exc_reraise`)；文件对象走 `pa_file_close`；早退 return/break/continue 走 `pa_handler_discard`+`__exit__`（cleanup 栈新增 with 项）。
- 140 typed literal：AnnAssign 非空 list 字面量按目标存储类型构造（stage0 typed_literal/want 口径）+ asm `list.new` 有元素时 kind 3→2 → 140 修复。
- 数据：corpus accepted **116→126（+8 有效）**（threading_lock + with_lock/StringIO/class ctx/nested/suppress/file + 07_coerce）；canonical 404 零回归；stage1 6/6；fixedpoint PASS。
- fail-closed：async with、Optional 管理器、带参/装饰 `__enter__/__exit__`、混合/元组 as。

## 2. legacy setjmp 异常路径 + for 类迭代（setjmp1）

- **setjmp 原语**：IR op `setjmp`（asm_parse 解析 `%d = setjmp %a`、asm_func 分派、asm_emit 发射 `movq <h>,%rdi; call _setjmp; movslq %eax,%rax`）；运行时 `pa_handler_push/leave/discard/pa_exc_clear/pa_exc_reraise`（普通 ABI、push 结果与 store.slot 融合）；regalloc 复刻 stage0 `regalloc_scan.cpp` 的 **handler-hazard** 槽提升排除（handler_flags 进程内传入）。
- **legacy setjmp try 路径**（stage0 lower_try_core 逐句 port + collect_zero_cost_tries 判据）+ **多实参 raise**（pa_raise_args）→ `254_configparser_errors`/`391_configparser_types_errors` IR+asm 逐字节。
- **for 类迭代协议**：用户/模块类 `__iter__`→`__next__` 老 setjmp 保护；**unknown 域算术/比较**（pa_any_arith/pa_any_cmp）+ iter/next/len/in 类协议 + unknown coerce/store_global + 间接调用 unknown 返回（pa_rc_temp_unknown/pa_dyn_boxret）。
- 数据：canonical **410/410**（404 旧 + 6 新）；corpus accepted **126→129**（stringio_iteration/551_secrets_accept/iter_protocol，0 回退）；IR 129、asm 128；stage1 6/6；fixedpoint PASS 129.6s。
- 拆分：lower 组新增 `lower_decl.py`/`lower_raise.py`（19 段，全部 ≤1200）。
- 负结论：`iter_protocol` IR 逐字节但 asm 差 **P3 type_tags ABI**（unknown-domain AnyArith/AnyCmp 触发 tag 阴影全局 `$t`、tag 区清零、pa_any_*_t；自举 asm 仅建模旧 AnyArith/AnyCmp）；weakref WeakSet（generator-for/list 适配）、393（AnyIterList+unknown 元素迭代）、361（类 __iter__ 返回 list 续接）仍 fail-closed。

## 3. tier C inline（inline1）

- `selfhost/opt_inline.py`（1185 行）：C++ `src/opt/inline.cpp` 移植——`inline#1 → rewrite_direct_calls → inline#2` 固定链；analyze_callee（形参替换/must-清零数据流）、inline_at（槽+vreg 重编号、单块就地/多块 CFG 手术、直返融合、ret_slot、Return 前槽释放）、collect_gfunc/recursive；门限保持 48 指令/12 块/24 点/256 增长。
- 门控：`--opt=inline`（独立链 = oracle 口径）、`--opt=all` = fold→inline→licm→ilv→bce（C++ 相对顺序）；默认零调用。
- **正确性**：默认路径 IR+asm **404/404 逐字节**；双实现 404/404；C++ 受控链 oracle **404/404 逐字节**；asm 超集 399/404（5 个 float 例仅栈帧大小差，运行全部一致）。
- **命中面**：canonical 236/404（649 内联点，指令 +9066、call 净 −587）；bench 4/12（binary_trees/collatz/matmul/spectral_norm，6 点，+164/−6）；tests/run 245/745（1701 点，+32494/−1600；196 例 IR 模型既有缺口 fail-closed）。可进 canonical 的 bench 7/12，**oracle 7/7 逐字节**。
- A/B（-O0 base vs -O0+inline，ABBA 7 轮）：±1% 噪声主导（matmul 两次抖动 ±31%）；nqueens/fib 候选 0（fib 递归保护；nqueens 唯一候选 83 指令超限）→ **-O0 口径不能判生产收益**，需在 C++ -O2 生产管线做「关 inline」隔离 A/B（下一轮）。
- 工时 ~38 min（含 3 次临时 oracle 构建 + 全闸门）。

## 4. 仓库状态

- canonical **410/410** 逐字节；stage1 6/6；stage2 fixed-point PASS；selfhost 全部 ≤1200（lower 19 段）。
- corpus：**accepted 129/745（IR 129、asm 128）**；语言覆盖轨迹 38→43→48→72→89→116→**129**。

## 5. 下一步（R51）

1. **生产性能判定（关键）**：C++ -O2 生产管线「开/关 inline」隔离 A/B（12 基准 × 15 轮 pin）→ 判定 inline 是真实杠杆还是仅 IR 干净；据此决定是否继续移植剩余 pass（slot forwarding/unroll 等）。
2. **P3 type_tags ABI**：unknown-domain tag 阴影全局/tag 区清零/pa_any_*_t 建模 → iter_protocol asm 逐字节 + 更多 unknown 域用例。
3. **模块类迭代余项**：weakref WeakSet（generator-for）、393（AnyIterList）、361（类 __iter__ 返回 list 续接）。
4. 编译速度检查（objective 项）：quickbench 对照确认自举源增长未拖慢 C++ 构建（只影响 selfhost 闸门耗时）。
