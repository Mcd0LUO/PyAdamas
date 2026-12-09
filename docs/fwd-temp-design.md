# 单次使用取值指令的临时槽免落盘（PYADAMAS_FWD_TEMP，默认开）

> 状态：**实现完成、静态验证通过；本轮未构建/未实测**（R7 分工：并行子代理只做
> 改动，构建与 A/B 由 lead 统一执行）。flag-off（`PYADAMAS_FWD_TEMP=0`）产物逐字节
> 不变，因此可以安全地按「先 asm 相同性、再 Ir、再 12 基准墙钟」三步验收。

## 0. 一句话结论

热点整数循环里最大的栈往返**不是变量槽**（6 个 callee-saved 早已分配干净），
而是**临时值**：取值类指令（`index.get` / `load.global`）的结果先 `store` 到 vreg
栈槽，紧接着的下一条指令又 `load` 回来。这类往返不需要更多寄存器、不需要活跃性
分析 —— 值的存活区间是「生产者结束 → 下一条指令读它」，中间没有第三条指令。
把结果留在它本来所在的寄存器（`%rax`）或干脆不落盘（别名到全局自己的内存操作数），
两条判据都只看 IR 结构。

## 1. 取证（build/lead @ 4d9de6c5，callgrind `--dump-instr=yes`，-O2 产物）

方法：`bench/compare/*.py` 编译成二进制后跑 callgrind，按指令地址聚合 self Ir，
筛出「操作数里出现 `(%rsp)`」的指令并按动态次数排序（脚本思路见 §5）。

| 基准 | 总 Ir | 栈引用 Ir 占比 | 最热的一对「store/load 同一 vreg 槽」 |
|---|---|---|---|
| collatz | 64,866,399 | 0.70% | —（内层循环已全寄存器：`n`=%rbp、`c`=%rbx，0 次栈访问）|
| sieve | 16,796,634 | 7.49% | `mov %rax,0x90(%rsp)` 500,000 + `mov 0x90(%rsp),%rdi` 500,000 |
| nqueens | 299,697,812 | 42.14% | `mov %rax,0x138(%rsp)` 10,103,868 + `cmpq $0,0x138(%rsp)` 10,103,868 |
| fib | 116,645,022 | 24.17% | `mov %rax,0x38(%rsp)` 3,524,577 + `add 0x38(%rsp),%rax` 3,524,577 |

同机 Go 对照（同源 `.go`，同 N）：collatz 53,231,248 / sieve 11,900,735 /
nqueens 191,205,115 / fib 102,867,905。

读法：

- **collatz**：内层 Collatz 循环（`while n != 1`，5,024,987 轮）在 `-O2` 下已把
  `n`/`c` 全放进 callee-saved，栈引用只在外层 50k 轮，占比 0.70%。**它的 Ir 差距
  （+12% vs Go）不在栈往返上**，而在指令选择/CFG（`andq`+`cmpq` 可并成 `testq`、
  每个 `if/else` 两支各多一条 `jmp`）；本轮不动，避免与默认开的闸门撞车。
- **sieve**：最热的一段是 `flags.append(1)` 的 500k 次循环 —— `%18 = load.global
  flags` 只被紧邻的 `call.rt pa_list_append(%18, …)` 用，却先 store 到 vreg 槽再
  装进 `%rdi`（3 条 → 可 1 条）。**这条是本轮主收益**。`while q < N` 的 `index.set`
  已被通用向量化（SSE2 store 循环），不再是瓶颈。
- **nqueens**：`place_1` 的 `if cols[c] == 0 and d1[row+c] == 0 and d2[row-c+n] == 0`
  三个 `index.get` 的结果各被紧邻的 `cmp.eq` 读一次；每次 2 条栈指令。
- **fib**：`fib(n-1)` 的返回值要跨第二个递归调用，只能落栈或占 callee-saved；
  函数目前只 push `%rbx`，再压一个 callee-saved 会让**每次调用（含叶子）**多付
  push/pop —— 14,098,306 次调用 × 2 < 7,049,155 条收益，**判负**（与
  `docs/ra-opt-design.md` §5.2 的记录一致）。本轮不碰。

## 2. 判据（两条，都是纯 IR 结构）

### (1) `IndexLoad`/`IndexLoadUnchecked` → 紧邻 `Cmp`：结果留在 `%rax`

`can_fuse_index_load_cmp(in, next)`（`src/backend/fuse.cpp`）：

- 生产者是 `IndexLoad`/`IndexLoadUnchecked`；
- `use_count_[dst] == 1` 且 `!cross_block_[dst]`（唯一读者就是下一条）；
- 下一条是 `Cmp` 且 `cmp.a == dst`（`gen_cmp`/`gen_cmp_branch` 都只读操作数）；
- 元素类型白名单 `Int`/`Bool`（浮点元素结果在 `%xmm0`；str 下标走 inline
  字符串快路径，结果不在 `%rax`；unknown/optional/定宽整数一律不碰）；
- `tag_.tags_enabled && vreg_tagged(dst)` 时跳过（P3 平行 tag 区要写 tag 字）。

命中后 `dst_loc_ = "%rax"`：`gen_index_load` 两条路径的最后一步
`move_to(dst_mop, kRax)` 因为 `dst_mop == %rax` 变成空操作（`move_to` 首行
`dst.text == src.text` 就 return），别名 `alias_[dst] = "%rax"` 供下一条 `Cmp` 读。
消费路径与既有 `can_fuse_bin_cmp_branch`（Bin→Cmp→Branch 留在 `%rax`）**完全同一套** ——
collatz 的 `cmpq $0,%rax` 就是那条路径的产物，先例充分。

### (2) `LoadGlobal` 只被紧邻的下一条指令读：整条 load 不发，别名到全局操作数

`can_fuse_load_global_direct(in, next)`：

- 生产者是 `LoadGlobal`，`use_count_[dst] == 1`、`!cross_block_[dst]`；
- 下一条指令的任一操作数（`a`/`b`/`c`/`args`）就是它（相邻 ⇒ 中间零条指令）；
- 类型排除浮点与 unknown（P3 tag 搬运），`vreg_tagged` 时跳过。

命中后该指令**不发射**：`alias_[dst] = global_mop(idx)`，消费者直接
`movq g(%rip), %reg`。正确性：原 `load.global` 与消费者之间相隔 0 条指令，
全局的值不可能变；被读对象本身是全局（GC 根），不会因为不写临时槽而漏标。
这条与既有 `try_forward_global_across_rc`（跳过一条 heap `load.global`、把值
转发进 `VCall` 接收者）是同一类推理。

## 3. 预测收益（静态指令计数，不是实测）

| 基准 | 触发点（动态次数） | 预测 ΔIr | 预测 Δ% |
|---|---|---|---|
| sieve | append 循环 500,000 × 2 条 | −1,000,000 | **−5.95%** |
| nqueens | cols 10,103,868×2 / d1 3,757,729×2 / d2 2,507,109×2 | ≈ −16,370,000 | **−5.46%** |
| collatz | 无命中（内层已全寄存器） | 0 | 0 |
| fib | 无命中（判负，见 §1） | 0 | 0 |

其余 8 个基准：`IndexLoad→Cmp` 形状只有 fannkuch 1 处（`__pa_main` 冷段）；
`LoadGlobal→紧邻消费者` 共 108 处静态命中，但除 matmul `run_2` 1 处外全在
`__pa_main` 的初始化段 —— 合计动态次数在噪声内，且该规则**只减不增**
（每个命中固定去掉 1~2 条指令、不新增指令、不多占寄存器）。墙钟预期：
nqueens 省掉的那一对是 store→load 转发（~5–6 cycle 延迟）落在三次 `index.get`
的内存依赖链上，IPC 收益应不小于 Ir 比例；sieve 省掉的两条在 append 紧凑循环里，
按 Ir 比例（−6%）估。

## 4. 回退与登记

- 开关：`PYADAMAS_FWD_TEMP`（**默认开**；`=0` 关闭）。读取点
  `src/backend/fuse.cpp::temp_fwd_on()`（函数内 static，进程读一次）；
  缓存键 `src/driver/build_cache.cpp` 已加 `PYADAMAS_FWD_TEMP`。
- `=0` 时两条判据都不进（同一个 `temp_fwd_on()` 前置），生成代码逐字节回到旧行为。
- 不在 `-O0/-O1` 生效（两条判据都要求 `opt_ >= 2`），与既有融合判据同口径。

## 5. 复现

```bash
# 两条判据的静态命中点（bench/compare 12 例）
for c in collatz sieve nqueens fib; do
  echo "== $c"; build/lead/pyadamas ir -O2 bench/compare/$c.py |
    grep -nE 'index\.get|load\.global' | head
done

# 动态取证：callgrind 按指令聚合并筛 (%rsp) 操作数（本文件 §1 的数字来源）
build/lead/pyadamas build -O2 --rebuild -o /tmp/b bench/compare/nqueens.py
valgrind --tool=callgrind --dump-instr=yes --callgrind-out-file=/tmp/nq.cg /tmp/b
objdump -d --no-show-raw-insn /tmp/b > /tmp/nq.dis
# → 解析 .cg 的 instr 计数（注意 `-N` 负偏移与 `calls=` 后一行的调用代价），
#   按地址并进 .dis，筛操作数含 (%rsp) 的指令排序

# A/B（flag off 必须逐字节相同）
PYADAMAS_FWD_TEMP=0 build/lead/pyadamas asm -O2 bench/compare/sieve.py > /tmp/off.s
build/lead/pyadamas asm -O2 bench/compare/sieve.py > /tmp/on.s
diff /tmp/off.s /tmp/on.s   # 期望：只剩 load.global->arg 的形态变化
cmp <(PYADAMAS_FWD_TEMP=0 build/lead/pyadamas asm -O2 bench/compare/fasta.py) \
    <(git stash list >/dev/null; build/lead/pyadamas asm -O2 bench/compare/fasta.py)
```

## 6. 未验证 / 风险

1. **未构建、未实测**：本轮两个 TU 用与构建完全相同的命令行做了
   `-fsyntax-only`（含 `-Werror -Wshadow -Wold-style-cast`），语义与实测数字均待
   lead 构建后补。
2. 判据 (1) 依赖「`gen_index_load` 两条路径最后都把值落在 `%rax`」这一实现事实
   （`src/backend/call.cpp`）；若将来某条路径改成别的寄存器，必须同步改判据
   —— 已在 `fuse.cpp` 注释里写明。
3. 判据 (2) 跳过 `load.global` 后该 vreg 的栈槽不再被写。它只在「生产者与消费者
   相邻」时触发，且值本身是全局；若将来引入「消费者可能重入并改写该全局且在
   读之前」的消费形态，判据必须重新审。
4. nqueens 的 42% 栈引用里还剩 `mov 0xa0(%rsp),%rax`（7.19M，LICM 提升的
   `row` 副本被溢出）与 `cmp 0x90(%rsp),%r14`（10.9M，循环上界 `n` 副本）—— 那
   是 6 个 callee-saved 已饱和 + 只读槽 load 别名（`PYADAMAS_RA_OPT` 的 P2）的
   地盘，两条都判过负/opt-in，本轮不重复投入。
