# 56 — R18 nqueens 守卫链融合发射：Ir −8.7%，墙钟负结论（2026-12-10）

> 结论：把 ILV 版本化守卫的「纯计算前导块 + ilv.chk 检查链」在发射期当虚拟块重排后，
> nqueens 入口守卫 **51 → 29 条/次调用**，Ir **211,990,083 → 193,466,445（−8.74%）**，
> 分支数/误预测逐条不变。但墙钟 **79.3–79.5 ms → 90.6–91.5 ms（+14~15%）**：
> 同 R14/R16/R17 记录的代码地址/DSB 布局效应——本机 nqueens 墙钟不由指令数决定。
> 因此 `PYADAMAS_GUARD_CHAIN` **保持 opt-in（默认关）**：默认产物 12 基准 asm 逐字节不变。

## 0. 口径

- 基线：`5233b311`（R17 合并后）。`build/lead/pyadamas` vs 私有构建 `build/nq`（同 flags，
  未碰 build/lead）。输入路径相同（`/src/luo-proj/pyadamas/bench/compare/nqueens.py`），
  默认（开关关）12 基准 `asm -O2` 与基线 **逐字节相同**（已核）。
- Ir/分支：`valgrind --tool=callgrind --branch-sim=yes`，nqueens N=12。
- 墙钟：`taskset -c 43` 绑核、A/B 交替、min/中位，25 轮（机器 loadavg 8~11，取最小值口径）。

## 1. 改动（`src/backend/guard_fuse.cpp`，opt-in）

- 触发：块名 `ilv.guard` 且末尾 `jump` 到 `ilv.chk` 链；逐检查块形状=`[Cmp, Branch]`、
  失败目标同一块、检查块唯一前驱、前导块纯计算（ConstInt/LoadSlot/Len/FieldLoad/
  8 种朴素的 int Bin；无调用/无内存写/无 tag/无浮点）、前导块所有 def 的使用都在链内。
- 发射：检查序驱动，单次使用值就地算进 `%rax` 紧邻 Cmp；多次使用值按检查序做
  `%r8/%r9` 两寄存器线性扫描（>2 同时活则整体放弃）；`LoadSlot` 别名到变量位置；
  瞬态 `Len`/`FieldLoad` 别名到元素自己的内存操作数（`(%rdx)` / `24(%rdx)`）；
  `add/sub` 的寄存器/立即数形态直接发 `lea`。检查的 CmpKind/操作数/fail 块不变。
- 失败/不满足任一前提 → 返回 false，整链走原发射路径（逐字节回退）。

## 2. 实测：Ir / 分支（nqueens）

| 指标 | 基线 | opt-in | 变化 |
|---|---|---|---|
| Ir | 211,990,083 | 193,466,445 | **−8.74%** |
| 分支数 | 34,992,076 | 34,992,109 | +0.00% |
| 误预测 | 5,838,601 | 5,838,599 | ±0 |
| 守卫段 | 51 条/次 | **29 条/次** | −22 |

生成的守卫序列（节选）：

```
leaq -1(%r12), %r8          # bm1 = n-1
movq 80(%rsp), %rax
cmpq (%rax), %r8            # bm1 < len(cols)
jge .Lf1_b3
cmpq $0, %rbx               # row >= 0
jl .Lf1_b3
leaq (%r8,%rbx), %r9        # max1 = bm1 + row
cmpq %rbx, %r9
jl .Lf1_b3
movq 88(%rsp), %rax
cmpq (%rax), %r9            # max1 < len(d1)
...3 条 kind 检查各 2 条...
```

## 3. 墙钟负结论（关键）

绑核 A/B（min，25 轮）：`nq.pa` 79.30–79.47 ms、基线的私有构建（`=0`）79.88 ms、
`PYADAMAS_GUARD_CHAIN=1` **90.64–91.47 ms**（+14.6%）。Go 64.2 ms、C++ 63.7 ms →
pa/Go 由 1.23 退化到 1.41。Ir 少了 8.7% 而墙钟慢 14%，与本机 R14/R16/R17 三次记录同向。

两组填充实验证明墙钟由**代码地址**而非指令数决定：

(a) 在融合序列末尾填**可执行** `nop`（破坏/移动热循环地址）：

| pad nop | 0 | 8 | 16 | 24 | 32 | 40 |
|---|---|---|---|---|---|---|
| min ms | 91.2 | 88.5 | **79.8** | **79.2** | 93.9 | 90.4 |

(b) `jmp` 后的**不可达**填充（不增执行指令，只在 32B 槽位间搬热循环；函数总大小恢复到基线
Δ=160B 时后续函数地址完全一致）：91.5 / 86.1 / 89.6 / 85.8 / 90.6 / 91.1 / 91.6 / 90.7 ms
——没有一个槽位回到基线 79.4 ms；恢复总大小也回不去，因为多处 `.p2align 5` 会重新分配填充，
热循环内部 offset 仍改变 18B（objdump 实测）。

结论：nqueens 的 1.23× 差距**不能**靠减少守卫/指令数解决；地址-对齐（DSB/分支别名）
才是主导项。守卫链融合的 Ir 收益是真的，但需要配合「热循环地址控制」才能兑现墙钟；
在本机盲调 padding 属于机器特定调参，不做。

## 4. 验证

- 默认关：12 基准 `asm -O2` 与基线**逐字节相同**（sieve/wordfreq/nqueens/collatz/nbody/
  spectral_norm/fib/matmul/binary_trees/fannkuch/fasta/mandelbrot 全 same）。
- opt-in（`=1`）：12 基准里**只有 nqueens** asm 变化；nqueens 输出 14200（N=12）正确；
  套件结果见 §5。

## 5. 闸门（opt-in 路径）

- suite（`PYADAMAS_GUARD_CHAIN=1 tests/run_tests.sh build/nq build/nq/pyadamas`）：**783/0 全绿**（exit 0）。
- difftest 子集（`PYADAMAS_GUARD_CHAIN=1 PYADAMAS_TEST_FILTER='3[0-4]*'`）：**33 用例 0 不一致**（exit 0）。
- 运行期 C 未改，无需 ASan。
- 默认路径不改变产物，常规闸门（suite/difftest/cache_key/bench-12x4）与基线等价。

## 6. 下一步（给 lead）

1. **热循环地址控制**：若要让 nqueens 兑现 Ir 收益，需要在 layout 里给「守卫后紧跟热循环」
   的形态做地址稳定/对齐实验（例如把守卫区挪到循环之后 + 回到基线地址的填充），
   否则任何缩短守卫的改动都会被地址效应吃掉（R16 克隆体、R17 第二入口同因）。
2. 该 pass 可保留为 opt-in：一旦布局问题解决，`=1` 直接兑现 −8.7% Ir（守卫 −43%）。
3. 若最终判定地址效应不可控，考虑反向：把 ILV 守卫从「每调用」改回「每循环一次」的
   形态（当前每递归调用一次），把 51 条/次的确定性成本去掉——但 R15 已论证块形状下界。