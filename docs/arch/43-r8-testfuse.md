# 43 — R8：整数热点循环的指令选择（零值测试融合 + 幂除就地算）

> 主题：collatz / sieve / fannkuch / binary_trees 的剩余「指令选择 / CFG」差距。
> 状态：**实现完成、静态验证通过；本轮未构建/未实测**（R8 分工：并行子代理只做改动，
> 构建与 A/B 由 lead 统一执行）。两个开关默认开、`=0` 产物逐字节回退。

## 0. 一句话结论

callgrind 指令级取证确认了 collatz 的剩余差距不在栈往返（内层已全寄存器），而在两条**冗余**：

1. `if n % 2 == 0` 被发成 `mov n,%rax; and $1,%rax; cmp $0,%rax; je` —— 4 条只为 ZF 服务；
2. `n = n // 2` 被发成 `mov n,%rax; sar $1,%rax; mov %rax,n` —— 结果又搬回同一个寄存器。

两条通用变换把它们分别并成 1 条 `testq $1,%x` 与 1 条 `sarq $1,%x`：
**collatz Ir 64,891,350 → 预测 48,172,696（−25.84%）**；fannkuch 唯一命中在冷路径（−0.12%）；
其余 10 例静态 0 命中 → 预测产物逐字节不变。

## 1. 取证（build/lead @ e042f4fb，`callgrind --dump-instr=yes --compress-pos=no`，-O2）

### 1.1 collatz 内层循环（`steps` 内联进 `__pa_main`，5,024,987 轮）

| 动态指令数 | 指令 | 归属 |
|---|---|---|
| 8,384,327 | `mov %rbp,%rax` | `%2` 取被除数（mod 5.02M + floordiv 3.36M）|
| 5,074,986 | `cmp $1,%rbp` / `je exit` | `while n != 1` 条件 |
| 5,024,987 | `and $1,%rax` | `n % 2` |
| 5,024,987 | `cmp $0,%rax` / `je even` | `== 0` + 分支 |
| 5,024,987 | `jmp odd` | else 边（两支各一条跳转）|
| 3,359,340 | `sar $1,%rax` | `n // 2` |
| 5,024,988 | `mov %rax,%rbp` | 结果搬回 `n` 的寄存器 |
| 1,665,647 | `mov $3,%rax` / `imul %rbp,%rax` / `add $1,%rax` | `3*n+1` |
| 5,024,987 | `add $1,%rbx` / `jmp loop` | `c += 1` + 回边 |

整程序助记符分布：`jmp` 18.21%、`cmp` 15.73%、`mov` 23.82%、`add` 10.48%、`and` 7.74%、
`sar` 5.18%、`imul` 2.57%。**每轮 3 条 `jmp`**（else 边 1.67M + 两支汇合到 `c+=1` 块 5.02M 中的
even 边 3.36M + 回边 5.02M）。

### 1.2 其它目标用例

| 用例 | Ir | 热点构成 | 可合并相邻对 |
|---|---|---|---|
| sieve | 16,820,844 | append 内联快路径（500k×3 条 load/store/load）、向量化 q 循环 517k×8 | **0**（`FWD_GLOBAL` 规则2 是已知 opt-in）|
| fannkuch | 34,932,340 | `mov` 45.53%（栈流量，RA 容量面）、`cmp` 10.52%、`test` 3.41% | 1 处在冷路径（40,396 次）|
| binary_trees | 6,519,929 | `rc_index_*` 分配/RC 占顶部 | 0 |

## 2. 变换 1：`PYADAMAS_INT_TESTFUSE`（默认开，`=0` 回退）

判别式（`src/backend/fuse.cpp::mask_zero_test`，纯 IR 结构）：

- `%a = bin.bitand %x, M`（M 为编译期常量）或 `%a = bin.mod %x, 2^k`（1 < 2^k ≤ 2^31）；
- `%a` 单次使用、不跨块（唯一读者就是下一条 Cmp）；
- 紧随 `%c = cmp.eq/ne %a, 0`（左右对称）且 `%c` 与 Branch 融合（`can_fuse_branch`）；
- 掩码 `M' ∈ [0, 0x7fffffff]`；被测操作数此刻是寄存器或内存。

发射：整组三条（Bin、Cmp、Branch）合成 `testq $M', %x` + 同一套条件跳转/fallthrough 选择
（`src/backend/block.cpp::gen_block`，同一次循环里消费，不跨迭代留状态）。

**为什么等价**：

- `testq $M', x` 的 ZF = `((x & M') == 0)`；`and` 之后再 `cmpq $0` 的 ZF 是 `((x & M') - 0 == 0)`，
  两者逐位相同（CF/OF 都是 0，SF/PF 也相同，但分支只消费 ZF/有符号比较标志，且本规则只接 Eq/Ne）。
- `x % 2^k == 0` ⟺ `(x & (2^k-1)) == 0`：Python 对正除数 `%` 的结果落在 `[0, 2^k)`，二进制补码下
  就是 `x & (2^k-1)`；对负数、`INT64_MIN` 都成立（同 `div_const.cpp` 幂快路径的证明）。
- 掩码非负且 ≤ `0x7fffffff` ⇒ `testq` 的 imm32 符号扩展与 64 位常量逐位一致。
- `%a` 只有这一个读者 ⇒ 值本身不可观察，删掉不改变任何语义。
- `testq`` imm, r/m64 是合法编码；`Cmp` 与 `Branch` 确实会被融合（block.cpp 先查 `can_fuse_branch`），
  不存在「Cmp 读一个没人写过的 vreg 槽」的状态。

**静态命中**（12 例 IR 扫描）：collatz 2（`steps` 本体 1 + 内联副本 1）、fannkuch 1、其余 0。

## 3. 变换 2：`PYADAMAS_INT_INPLACE_DIV`（默认开，`=0` 回退）

`src/backend/ops.cpp::gen_bin_int` 的「目标位置就是左操作数寄存器」就地分支（原本覆盖
`add/sub/mul/and/or/xor/shl/shr`）扩展到 `floordiv`/`mod` 的**正 2 的幂除数**：

- `x // 2^k` → `sarq $k, %x`（算术右移即 floor 除法，补码下对负数/`INT64_MIN` 成立）；
- `x % 2^k` → `andq $(2^k-1), %x`；
- 与 `gen_div_const` 的幂快路径逐条对应（同一条 AND/SAR），只是不再经 `%rax` 中转；
- 非 2 的幂/负除数/除数不是立即数时**不进**这条分支，逐字回退到 `gen_div_const` 通用路径；
- `opt_ >= 2` 才生效（`-O0/-O1` 不变）。

**静态命中**：collatz 2（`steps` 本体 1 + 内联副本 1）、其余 11 例 0。

## 4. 12 用例预测（callgrind Ir，确定性口径）

预测方法：基线二进制 objdump + callgrind 逐地址计数，对 1.1 的两条 asm 形态求「被删条数 − 新增条数」。

| 用例 | 基线 Ir | A 预测 | B 预测 | 合计 ΔIr | Δ% |
|---|---|---|---|---|---|
| **collatz** | 64,891,350 | −10,049,974 | −6,718,680 | **−16,768,654** | **−25.84%** |
| fannkuch | 34,932,340 | −40,320 | 0 | −40,320 | −0.12% |
| sieve / binary_trees / nqueens / fib / matmul / mandelbrot / fasta / spectral_norm / nbody / wordfreq | — | 0 | 0 | 0 | ±0（预测 asm 逐字节不变）|

墙钟预期：collatz 的删除全部落在内层热点（每轮 −4 条有效指令），按 Ir 比例估 −18~25%；
但分支预测/解码带宽不一定线性，lead 实测为准。

## 5. 回退与登记

- `PYADAMAS_INT_TESTFUSE`（默认开，`=0` 关）：读取点 `src/backend/fuse.cpp::int_testfuse_on`
  （函数内 static，进程读一次）；缓存键 `src/driver/build_cache.cpp` 已登记；
  registry `tools/config_registry.def` 已登记。`=0` 时判据直接返回 false，产物逐字节回到旧行为。
- `PYADAMAS_INT_INPLACE_DIV`（默认开，`=0` 关）：读取点 `src/backend/ops.cpp::int_inplace_div_on`
  （匿名命名空间 static）；缓存键/registry 同上。`=0` 时与旧 `gen_div_const` 路径逐字节相同。
- 两个开关都要求 `opt_ >= 2`，`-O0/-O1` 产物不变。

## 6. 负结论（记录，免得下轮重复做）

1. **sieve 没有可合并的相邻指令对**。热点是 append 内联快路径（`load.global flags` → vreg 槽 →
   `%rdi` 的 3 条往返，500k×3 Ir = 8.9%）+ 向量化 q 循环；前者是 R7 的 `FWD_GLOBAL` 规则 2
   （默认关，因 fib +6.06% 未定位）。不是 and+cmp / setcc+movzbq / test+cmp 面。
2. **fannkuch 剩余是栈流量而是指令选择**：`mov` 占 45.5%，属 RA 容量地盘（R6 已记录同结论）；
   唯一的零值测试命中在冷路径（40,396 次），收益 0.12%。
3. **binary_trees 是分配/RC 面**：热点前几名全是 `rc_index_*` / `rc_alloc_core` / `pa_rc_dec_unknown`。
4. **`jmp`→`jmp` 链在 12 例中不存在**：扫全部 12 例的 asm，「块内只有一条 `jmp`」的块都不是任何
   跳转目标（referenced=0）→ 跳转线程化无可消对象。
5. **`cmpq $0` / `testq` 双发未发现**：12 例 asm 里没有相邻的「`testq %r,%r` + `cmpq $0,%r`」形态。
6. **collatz 剩余的 3 条 `jmp`/轮需要块重排**：`else` 边（1.67M）+ even 支汇合到 `c+=1` 块（3.36M）
   的 `jmp` 只能靠「把热后继排成 fallthrough」消掉（估 −7.8%），回边 5.02M 需要循环旋转。
   块重排会改变全部 12 例代码布局，风险面远大于本轮两条局部变换，**留 R9**（需要 layout pass + 全量 A/B）。

## 7. 未验证 / 风险

1. **未构建、未实测**（子代理不构建）：`src/backend/{fuse,block,ops}.cpp` 与
   `src/driver/build_cache.cpp` 用与 build/lead 相同的命令行做了 `-fsyntax-only` 通过；
   `tools/check_config_registry.py` 与 `tools/check_structure.py` 通过（AsmGen 方法预算按流程
   225→226，字段不变，已记入 `docs/arch/12-architecture.md`）。
2. 变换 1 依赖「`can_fuse_branch` 在两条相邻指令上是纯判据」与「Cmp 的值只被 Branch 用」，
   判据在 block.cpp 里先查 `can_fuse_branch` 再查 `mask_zero_test`，不满足时整组不动。
3. 变换 1 只接默认 `int`（i64）；定宽整数走 `gen_bin_int_fixed` 的另一套归一化路径，未逐宽度实测，
   暂不收（对 12 基准零影响）。
4. 变换 2 的条件里 `d.kind == Reg && sa.text == d.text` 是既有就地分支的判据；新分支复用它，
   因此与 `add q` 就地算共享同一套「目标位置就是左操作数」的安全性推理。
5. 按 AGENTS §3：不涉及 `runtime/` → **不需要全量 ASan**；若 lead 想加保险，对 collatz 单用例
   `build --asan` 跑一次即可。

## 8. 复现要点

```bash
# 逐指令热点（脚本思路：解析 .cg 的 instr 位置 + objdump 映射，按地址聚合 self Ir）
build/lead/pyadamas build -O2 -o /tmp/collatz bench/compare/collatz.py
valgrind --tool=callgrind --dump-instr=yes --compress-pos=no --callgrind-out-file=/tmp/c.cg /tmp/collatz
# 必须带 --compress-pos=no：压缩位置形式会丢绝对地址（本轮踩过）

# 形态扫描（静态）
build/lead/pyadamas ir -O2 bench/compare/collatz.py | grep -nE 'bin\.(mod|bitand|floordiv)'

# 回退逐字节
PYADAMAS_INT_TESTFUSE=0 PYADAMAS_INT_INPLACE_DIV=0 build/lead/pyadamas asm -O2 bench/compare/collatz.py
# 应与改动前 asm 逐字节相同
```

## 9. 与 R7 结论的关系

`docs/arch/42-r7-results.md` §5 记录 collatz 18.4ms vs Go 25.7ms（已反超）、但 `docs/fwd-temp-design.md`
§1 记录 Ir 仍 +12% vs Go（64.89M vs 53.23M）。本轮两条变换预测降到 48.17M，**Ir 首次低于同源 Go**
（−9.5%）；wall clock 是否同向由 lead 的 12 基准实测判定。