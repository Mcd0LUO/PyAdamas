# 52 — R15 nqueens 入口 ILV 守卫「9 合 1」：量化下界与负结论（2026-12-10）

> 结论：按 R14 §8.1 设想的「9 个 `ilv.chk` 合成单块 + bool AND、跨块值落 r8–r11」在本后端上**不可行**（估算会比现状多 ~15 条/次进入）。逐项量化后，现状 51 条/次已接近当前 codegen 原语下的下界；可动的只有 ~5 条（单块符号位折叠，≈−0.8% nqueens Ir）。真正的杠杆是「每调用固定开销」（守卫 48.8M + prologue/epilogue 19M = nqueens Ir 的 32%），需要跨过程/调用点方案，不是守卫块形状问题。

## 0. 口径

- 基线：`3fbb6b9f`（R14 合并后）。`build/lead/pyadamas` 编译 `bench/compare/nqueens.py`，`valgrind --tool=callgrind`：**Ir 212,846,966**（与 R14 文档 212.85M 一致）；墙钟 min 0.07s（loadavg 高，仅记录）。
- 守卫段静态指令数：`place_1` 的 `bb12 (ilv.guard)` + `bb13..bb21 (ilv.chk)` 共 **51 条**（asm `-O2`，`.Lf1_b12`…`.Lf1_b21`）。调用次数（callgrind 反推）：place 总调用 856,189、其中 `row==n` 返回 14,200 ⇒ **守卫进入 841,989 次**；51×841,989 ≈ 42.9M。R14 文档的 48.8M 还含 bb1 的 5 条 ×841,989 ≈ 4.2M 与入口 `cmp/je`，口径对得上。
- 9 个检查的真值：cols 1 条（`bound-1 < len(cols)`）、d1 3 条（`row>=0`、`max1>=row` 回绕、`max1<len(d1)`）、d2 2 条（`min2>=0`、`row+n<len(d2)`）、kind 3 条。**nqueens 里 9 条每次全部通过**（不存在被跳过执行的检查块）。

## 1. 现状开销分解（实测 asm）

| 部分 | 条数 | 内容 |
|---|---|---|
| gcompute（bb12） | 30 | 10 个值 × (2 条计算 + 1 条 `movq %rax, N(%rsp)` 落栈) |
| 9 个 ilv.chk | 21 | 每检查 `cmp (+1 条取操作数) + jcc` |
| 合计 | **51** | 跨块值只能栈中转：10 store + 13 load 全部是额外成本 |

gcompute 的 10 个值：`bm1=bound-1`、`len0/1/2`、`max1=bm1+row`、`off2sum=row+n`、`min2=off2sum-bm1`、`kind0/1/2`。

## 2. 负结论 A：单块 + bool AND（R14 §8.1 方案）

实测 bool 物化成本（`/tmp/t_and.py`，`(a<b)&(c<d)&(e==g)`，`-O2`）：每个条件 `cmp + setcc + movzbq + movq %rax,槽` = **4 条**，`bin.and` 3 条（有块内临时池也仍有 2 条：`and` 需读/写累加器）。

- 9 个条件单块形式 ≈ 9×3（cmp+setcc+and，最佳假设）+ 8 and + test/jcc ≈ **37 条**，已超过现状 9 个 chk 块的 21 条；再加 gcompute，守卫 ≥ 60 条（>51）。
- 「跨块值落 r8–r11」也不成立：SysV 的块内临时池只有 **r8/r9**（`src/common/target_abi.cpp:32-34`，r10/r11 留给变量分配）；单块内 10 个值仍必须落栈（块内临时池按 2 个寄存器线性扫描）。
- 结论：**不做**。bool AND 把「1 条宏融合的 jcc」换成「3 条物化 + and」，x86 上纯亏。

## 3. 负结论 B：把守卫段 alias 延长到相邻块（跨块 vreg 进 r8–r11）

现状 10 个跨块值里，x86 允许 `cmp/add/sub` 直接吃内存操作数，所以落栈的真实额外成本是：10 条 store + 只有 13 条 load 中约 9 条（其余已折进指令）。若把 4 个最长寿的值改驻 r8–r11：

- 省 4 条 store + 4~6 条 load ≈ **8~10 条/次**；但 Bin 的值仍要「mov 到 rax → 算 → mov 到寄存器」（dst=寄存器时 GenBinInt 的 3 条与 dst=栈槽时完全相同，`src/backend/ops.cpp:441`），不能省。
- 代价：区域级活性 + 与 r8/r9 块内池互斥 + 单入口 call-free 链判定，约 150 行后端改动；收益上界 10/51 = 19.6% 守卫 ≈ **−4.2M Ir（nqueens −2.0%）**，实测只可能更少。
- 结论：ROI 负，不做（除非同时重做 Bin 代码生成，见 §7）。

## 4. 负结论 C：把单次使用值的计算搬进各自 chk 块（重算代替栈中转）

逐条比对生成 asm：`len0/1/2` 在 gcompute 是 `load.slot(融合) + mov (%rax),%rax + store` = 3 条，chk 里 `mov 槽,%rax + cmp + jcc` = 3 条；搬进 chk 后 `load.slot(融合) + mov (%rax),%rax + store + cmp + jcc` = 6 条 —— **总数完全不变**（Len/FieldLoad 没有「结果留在 %rax 直接给 Cmp 用」的融合，见 `src/backend/fuse.cpp`）。kind 同样。
- 结论：0 收益，不做。

## 5. 剩下的唯一可做项：单块「符号位折叠」（估 −5 条，仍不值得）

9 条检查都等价于「某个有符号中间量 < 0」：`len-max-1`、`-kind`、`row`、`max1-row`、`min2`。把它们的 OR 收进一个块、末尾 `testq/js` 一次跳失败（`a|b == 0 ⇔ a=b=0`，语义对任意整数成立；溢出时符号位同样 fail-closed，因为溢出结果与被比较量反向）。估算：gcompute 4 个共享值 12 条 + 折叠块 34 条 = **46 条**（−5，≈−0.8% Ir），且需要为每个「差」额外取反/减 1 的边界论证。结论：记录不实现。

## 6. 途中发现的真实回归（本分支附带修复，`PYADAMAS_BT_P0A`）

`src/backend/regalloc_temp.cpp::temp_reg_op_ok` 在 0.951（`f3301b92`）加「unknown 操作数的 Len 会真调用」门禁时把检查体写进了第一组 case 标签中间，**组尾丢了 `return true`**：整组（ConstInt/LoadSlot/LoadGlobal/ConstStr/FuncAddr/Mov…）都落进 Len 的 unknown 检查，`in.a==kNoReg` 的取值类指令一律判「不安全」→ **块内临时寄存器池 {r8,r9} 几乎全函数失效**（实测 bool 表达式、ilv 守卫、nqueens 入口段一个 r8/r9 都不再分配）。

修复方式（`src/backend/regalloc_temp.cpp`）：取值类 case 组直接 `return true`，Len 独立成 case 保留 unknown 门禁；`PYADAMAS_BT_P0A` 默认开、`=0` 逐字节回退（12 基准 asm md5 与基线全同，已核）。修复后实测 12 基准 Ir（callgrind，逐例）：sieve −9、collatz −1、fannkuch −23、spectral_norm −9、nbody −49、mandelbrot −709、matmul +65、fasta −9、binary_trees **−8,214**、fib +5、wordfreq −23、nqueens −1（相对 212.85M）。即 **±0.00%（binary_trees −0.13%）**：热点块多数含 `call.rt`（池本来就不借），无调用块已被 `dst_loc_` 转发融合覆盖。→ 该回归不构成性能杠杆，但会误导「块内 alias」类分析；按「默认开必须可回退」进 registry + 缓存键（`tools/config_registry.def` / `src/driver/build_cache.cpp`），供 lead 决定是否并入。

## 7. 建议的下一轮方向

1. **每调用固定开销**：nqueens 的 Ir 里守卫 48.8M（23%）+ prologue/epilogue 19M（9%，842k×22 条：6 push/pop + sub/add + 5 实参落地 + 栈地板检查）≈ 32%。守卫的 len/kind 部分在所有递归调用间**不变**（shape-inert 已证明 place 不改长度/种类）：值得做「调用点特化/跨过程已证明标志」而不是继续抠块形状。
2. 若继续做守卫单块：先改 **Bin/Un 代码生成**（dst 是寄存器时 mov→rax→op→mov 三条；lea 折叠 `PYADAMAS_LEA_BIN` 曾让 nqueens −3.52% Ir，但 collatz 墙钟 +18.5% → 需要按函数/循环决策），否则守卫下界就是 ~45 条。
3. 墙钟与 Ir 脱节（R13 布局先验已修一版），继续拿 nqueens Ir 前先确认墙钟归因（DSB/分支）。

## 8. 复现

```bash
build/lead/pyadamas asm -O2 bench/compare/nqueens.py | sed -n '/---- place_1/,/---- /p'   # 守卫段 51 条
build/lead/pyadamas build --rebuild -o /tmp/nq bench/compare/nqueens.py
valgrind --tool=callgrind --callgrind-out-file=/tmp/cg.out /tmp/nq   # summary: 212846966
callgrind_annotate --auto=yes /tmp/cg.out                            # 行级：foo 反推调用数
PYADAMAS_LOOP_OPT=1 ...  # 关 BCE/跳转线程化做对照（nqueens 268.0M）
```
