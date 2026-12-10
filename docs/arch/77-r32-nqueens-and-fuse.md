# 77 — R32/nq10：nqueens 分支less 改造（手写 asm −52.8%，编译器实现需配套强度削减）

> **R33 更正（2026-12-11）**：本文 §3 的 and_chain 实现有语义 bug（合并后真边未指向
> body，真分支体不可达被删），因此 §3 的「+28~34%」测的是 fallback 循环的代价，不是
> 合并形态的代价；§2 的 V1c 手写实验结论仍成立。配套的仿射强度削减已在
> [79-r33-affine-ptr.md](79-r33-affine-ptr.md) 落地（nqueens pin 1.138→0.612）。

> 目标：nqueens pin 1.13 → <1.08。R25/R26/R27 结论：Ir 171.1M / 误预测 5.84M，其中
> check 行 4.90M = 83.85%；Go 191.2M Ir 却快 15% → 差距在 IPC/前端。本轮验证了
> 「数据相关短路分支是墙钟主因」并给出可行形态，但**编译器侧只落地方案的一半**，
> 默认关（opt-in）；完整收益需要配套的仿射下标强度削减。

## 0. 口径

- 机器：48 核容器（loadavg 6–13，其它子代理并行），`taskset` 绑单核、A/B 交替、
  min-of-N（N=15–41）；墙钟含进程启动（约 2–4ms，两侧同口径）。
- 编译器：基线 `build/lead/pyadamas`；本轮私有构建目录
  `/src/luo-proj/.wt/p40-nq10/build/nq10`（未碰 `build/lead`）。
- Ir/分支：`valgrind --tool=callgrind --branch-sim=yes --dump-instr=yes --collect-jumps=yes`。
  注意 callgrind 是 2-bit 模拟器，Bcm 只用于相对排序。
- 用例：`bench/compare/nqueens.py`（N=12，三数组 and 检查 + 递归），输出 14200。

## 1. 基线画像（callgrind，171,110,840 Ir / 31,623,928 Bc / 5,839,082 Bcm）

热循环在 `place_1$ng`（842k 次调用 / 10,103,868 次内层迭代）：

| 地址 | 源码 | Bc | Bcm | 误预测率 |
|---|---|---|---|---|
| 0x5b08 | `if cols[c] == 0`（jne） | 10,103,712 | **3,029,936** | 30.0% |
| 0x5b2c | `and d1[row+c] == 0` | 2,915,596 | **1,182,365** | 40.6% |
| 0x5b59 | `and d2[row-c+n] == 0` | 1,664,987 | **683,982** | 41.1% |
| 0x5bec | `for c in range(n)` 回边 | 10,103,712 | 923,240 | 9.1% |

分支频率（CPython 模拟同算法精确计数）：迭代 10,103,868；cols 空 2,915,740
（28.9%）；d1 空 1,665,120（16.5%）；三者全空 841,976（8.33%）。
即三次短路分支的 taken 比例分别是 71.1% / 71.4% / 71.9%，全部数据相关。

## 2. 手写 asm 实验（可行性证明）

用 `pyadamas asm -O2` 拿到 `.s`，手工改写后 `as` + 与 `build/lead/rt.o` 同样
参数 `ld` 重链（roundtrip 未改动时与 `pyadamas build` 产物**逐字节相同**）。

### 2.1 方案 V1c：三条件急切求值（OR 合并）+ 仿射 data 指针 + 热路径 fall-through

改写要点（都是通用形态，不含用例特判）：

1. 三个 `cmp.eq(x,0)` 合并成 `or` 两个 8 字节元素、只留一个 `je`（8.3% taken）；
2. 三个数组的 data 指针在循环前置块算成 `data + row*8` / `data + (n+row)*8`，
   循环内 `cols` 指针 +8、`d1` 指针 +8、`d2` 指针 −8（下标计算整条消失）；
3. 循环体 9 条（3 条 `movq/orq` 内存操作数 + 3 条指针推进 + `cmp/jb`），
   成功路径（8.3%）整体挪到 loop 外，热路径只有 1 条 taken 分支；
4. 成功块的 1/0 写回直接用指针（不再重算下标）。

热循环最终形态（9 条 + 1 条 taken 分支）：

```
.Lloop:
	movq (%rbx), %rax        # cols[c]
	orq  (%r12), %rax        # | d1[row+c]
	orq  (%r13), %rax        # | d2[row-c+n]
	je   .Lsuccess           # 只有 8.3% 迭代进成功块（块外提）
	addq $8, %rbx            # cols 指针 +8
	addq $8, %r12            # d1   指针 +8
	subq $8, %r13            # d2   指针 -8
	cmpq %rbp, %rbx          # rbp = cols_data + n*8
	jb   .Lloop
```

| 指标 | 基线 | V1c | 变化 |
|---|---|---|---|
| 墙钟 min（N=41） | 73.29 ms | **34.56 ms** | **−52.8%** |
| 墙钟 median | 73.56 ms | 35.31 ms | −52.0% |
| Ir | 171,110,840 | **167,634,714** | −2.0% |
| Branches | 31,623,928 | 27,043,093 | −14.5% |
| Bcm | 5,839,082 | **1,842,446** | **−68.5%** |
| 输出 | 14200 | 14200 | 一致 |

结论：**误预测 4M × 约 15 周期 ≈ 60M cycles 是墙钟主因**；把三次数据相关分支并成
一次后，即使 Ir 基本不变，墙钟减半（IPC 0.78 → 1.6）。

### 2.2 反证：只改布局（失败路径 fall-through）—— 判负

V4：保留三次短路分支，只把「失败→inc→回边」放进 fall-through、检查链挪到 loop 外。
墙钟 76.97 vs 73.63 ms = **+4.5%**。布局不是主因，分支优先级必须靠「减少分支」。

## 3. 编译器实现：opt/and_chain.cpp（默认关）

新增 O2 pass：把 `cmp.eq(x_i, 0)` 的链式分支改写成「急切算完 + OR 合并 + 单分支」。
判据（全部满足才变换，否则原 CFG 逐字节不变）：

- 头块 Branch 条件 = `cmp.eq(x0,0)`，x0 为 int 类；真边块是测试块（单前驱、非终止指令
  全部「纯且不抛」= `inst_is_pure && !opt_may_raise`）且假边与头块假边同块 F；
- body 单前驱、链长 ≤6；被搬动 dst 的使用点只允许在链块自身 ∪ body；
- 带 EH/生成器的函数整段不做。

**实测判负（作为默认开）**：

| 版本 | 墙钟 min | vs 基线 | 说明 |
|---|---|---|---|
| 基线 | 72.50–73.12 ms | — | |
| and_chain（放 list_data_ptr 前） | 98.20 ms | **+34.3%** | data 指针提升被打散，循环内重载 data |
| and_chain（放 list_data_ptr 后） | 93.05 ms | **+28.3%** | 提升保住，但急切下标 + OR 落栈 |

原因（`nq_new2.s` 计数）：循环体 **10.8 → 21 条/轮**：

- 三个急切 load 的下标计算每轮执行（`row+c` 3 条、`(row-c)+n` 4 条）；
- 两个中间值先落 vreg 栈槽再 `orq mem, %rax`（每条 +1 store）；
- callgrind 实测（当前编译器重新编译、输出一致）：Ir **171.1M → 312.7M（+82.8%）**、
  Bc 31.6M → 58.3M、Bcm 5.84M → 6.34M。合并后的 91.5%-taken 单分支在 2-bit
  模拟器上同样被高估误预测，但真正的问题是 Ir 暴涨：墙钟净 +28%。

**盈亏平衡分析**：基线 IPC≈0.78、新形态 IPC≈1.6，墙钟打平要求循环 ≤15 条/轮；
当前 21 条。手写 asm 的 9 条来自「仿射下标强度削减 + load→OR 内存操作数融合」，
两者都是通用优化、与用例无关。

### 3.1 默认关与回退

- `PYADAMAS_AND_FUSE` 默认 **off**（=1 开）；已登记 `tools/config_registry.def`
  （experimental/off/codegen=1/cache=key）并进 `build_cache.cpp` 缓存键。
- 默认产物逐字节回退验证：bench/compare **13 例** + bench/realistic **7 例** 的
  `asm -O2` 与 `build/lead` 产物 `cmp` **全部 IDENTICAL**；nqueens 墙钟 A/B
  **0.991**（min-of-21，噪声内）。

### 3.2 语义验证（opt-in 路径）

- 默认关：全量 difftest **735 个用例 / 0 不一致**。
- `PYADAMAS_AND_FUSE=1`：首轮 difftest 抓到 **39_match_advanced** 1 例错值
  （O2 输出 y-axis y-axis vs O0 origin y-axis）。根因：短路链的前置条件常是
  后置 load 的**空指针守卫**（`if xs and xs[0] == 0` 形态），把 `FieldLoad`
  提前会在空指针上解引用；`opt_may_raise` 不把 FieldLoad 当可能抛。
  修法：可提前指令改白名单 —— 只放行常量/槽读/算术/比较 + **raw_data_base**
  的 unchecked 下标装载（提升后的 data 指针有 len>0 的边界证明 ⇒ 非空）；
  FieldLoad/PtrLoad/Len/LoadGlobal 一律不动。修后 AND_FUSE=1 全量 difftest
  **735 / 0**。
- 该教训对「下一步」同样适用：强度削减引入的指针/load 提前求值必须证明
  基址非空，且只对边界已证的 unchecked 访问生效。

## 4. 下一步（按收益排序，均通用）

1. **仿射下标强度削减**（估 −6~8 条/轮，墙钟 −30% 以上）：循环内
   `data[inv + iv]`（iv 每轮 ±1）→ 前置派生基址 `data + inv*8` 存提升槽，
   访问用 `base[iv]`；`data[inv - iv + k]` 反向同理（or 保持 `(inv2 - iv)` 两条）。
   机制可复用 R26 `list_data_ptr` 的 callee-saved 缓存槽；需要扩展为可循环更新值
   （store.slot/load.slot 在寄存器化槽上 == 寄存器别名，每轮 1 条 add）。
2. **load→Bin 内存操作数融合**（估 −4 条/轮）：`IndexLoadUnchecked` 单次使用且紧邻
   `Bin(BitOr/BitAnd/BitXor)` 右操作数时整条装载不发，别名到元素内存操作数
   （`orq (base,idx,8), %rax`）。非 raw 路径已有 mem-cmp 机制；raw_data_base 路径
   （`gen_index_unchecked_load_raw`）需补 `idx_mem_alias_` 回填 + `can_fuse_*_bin`。
3. 热路径布局：合并后的 `je` 成功块整体外提，inc+回边做 fall-through（手写版即此形态）。
4. 以上落地后再把 `PYADAMAS_AND_FUSE` 默认开，跑 full/difftest + 12 基准。

## 5. 未验证 / 风险

- 手写 asm 的 V1c 只证明了「形态可行」，其 `data+row*8` 基址推导依赖 nqueens 的
  边界守卫；通用化必须先证明 `inv` 在循环内不变、`iv` 每轮步长 ±1、且下标恒在界内
  （可复用 list_data_ptr 的 unchecked 前提）。
- callgrind Bcm 与真实 TAGE 有偏差；墙钟结论以 taskset min-of-N 为准。
- 若强度削减无法把循环压到 ≤15 条/轮，and_chain 默认开不应放开。

## 6. 复现命令

```
# 手写 asm A/B（/tmp/nq10 为临时目录，脚本未入库）
pyadamas asm -O2 bench/compare/nqueens.py > nq_base.s
as --64 -c -o mod.o nq_v1c.s && ld <同 build 的 ld 参数> mod.o build/lead/rt.o -o nq_v1c
python3 ab.py ./nq_base ./nq_v1c 41        # taskset 绑核 + 交替 + min/median
valgrind --tool=callgrind --branch-sim=yes --dump-instr=yes --collect-jumps=yes ./nq_v1c

# 编译器实现（默认关）
PYADAMAS_AND_FUSE=1 pyadamas build -O2 bench/compare/nqueens.py -o /tmp/nq_fuse
```

## 7. 产物

- `src/opt/and_chain.cpp`（新 pass，默认关）、`src/opt/detail.h`、`src/opt/opt.cpp`、
  `CMakeLists.txt`、`tools/check_pass_order.py`（30 个 pass）、`docs/arch/00-overview.md`、
  `tools/config_registry.def`、`src/driver/build_cache.cpp`。
