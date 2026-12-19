# 79 — R33/nq11：nqueens 配方落地（仿射指针 + 装载→Bin 融合），AND_FUSE 转正默认开

> 目标：nqueens pin 1.13 → <1.05。R32 结论是「and_chain 只合并分支、缺强度削减 =
> 墙钟 +28~34%，默认关」，并判断打平需要循环 ≤15 条/轮。本轮落地两块通用优化，
> 结果 **pin 1.138 → 0.612（墙钟 −45.9%）**；同时发现并修正 R32 合并进来的
> and_chain **语义 bug**（真分支体被静默删除），R32 的 +28% 测量口径随之作废。

## 0. 口径

- 机器：48 核容器（loadavg 12.7–23.6，其它子代理并行）。pin-min：`bench/pinbench.py`
  绑核 + 15 轮交替，报 min/median；`bench/compare/run_compare.py --pin --pin-rounds 15`。
  另有直接 A/B（taskset 绑核、21 轮交替）作旁证。
- 编译器：基线 `build/lead/pyadamas`（cb580ee8）；本轮私有构建
  `/src/luo-proj/.wt/p41-nq11/build/nq11`（未碰 build/lead）。
- Ir/Bc/Bcm：`valgrind --tool=callgrind --branch-sim=yes`（2-bit 模拟器，Bcm 只作相对
  排序）。用例 `bench/compare/nqueens.py`（N=12，输出 14200）。

## 1. 起点修正：R32 的 and_chain 是错的（负结论更正）

R32 合并的 `opt/and_chain.cpp` 把链式分支改写成「OR 合并 + 单分支」时，**没有把新
分支的真边指向 body**（`term.target` 仍是链上第一个测试块；变换后那个块只剩
`jump else`）。后果：链的真分支体变成不可达块，被 `prune_blocks` 删掉。

最小复现（R32 二进制，`PYADAMAS_AND_FUSE=1`）：

```python
def f(a: int, b: int) -> int:
    if a == 0 and b == 0:
        return 7
    return 3
print(f(0, 0))   # 期望 7；R32 opt-in 路径输出 3
```

在 nqueens 上这使 ILV 版本化快路径的守卫链（`cmp.eq(elem_kind,0)` 链）被合并后
失去后置块 → 快路径整段不可达 → 实际执行的是**带边界检查的 fallback 循环**。
因此 R32 测到的「and_chain +28~34%」测的是 fallback 路径，不是它想测的 21 条/轮
合并形态（那段 asm 只存在于未被调用的 guard-spec 克隆 `place_1$ng` 里）。
修正：`apply_chain` 里 `term.target = c.body; term.target2 = c.else_blk;`。

## 2. 实现（三块，均可 =0 逐字节回退）

### 2.1 仿射下标强度削减（`opt/affine_ptr.cpp`，`PYADAMAS_AFFINE_PTR` 默认开）

在 `list_data_ptr`（R26）之后、`and_chain` 之前调用（复用同一次 opt_stats 注册）。
对已缓存 data 指针的 raw 访问，把「缓存槽存 data 指针」升级成「存派生指针」：

- 下标解析成 `coef*iv + C`：coef = ±1；`iv` 是循环归纳槽（循环内唯一写、形如
  `iv ± K`、写块支配唯一回边源块 ⇒ 每轮恰好推进一次）；`C` 是循环不变量表达式
  （定义块支配前置块）。
- `coef=+1`：前置块算 `P = data + C*8` 存回原缓存槽，访问改写为 `P[iv]`
  （`iv` 本就在寄存器 ⇒ 一条 `movq (P,iv,8)`，每轮零额外开销）。
- `coef=-1`：前置块按入口 `iv` 求值 `P = data + C*8 - iv*8`，在 iv 写块里每轮
  `P -= K*8`，访问改写为 `P[0]`。
- fail-closed：该缓存槽循环内若有 StoreSlot（调用后重载）整组放弃；循环内该槽的
  **全部** raw 访问必须解析成同一个仿射式，否则整组放弃；带 EH/生成器的函数不做。
- 配套后端：raw 装载/存储的常量下标折成基址位移（`P[0]` 不再先搬立即数进下标寄存器）。

### 2.2 装载→整数 Bin 内存操作数融合（`backend/gen_block.cpp`，`PYADAMAS_LOAD_BIN_MEM` 默认开）

单次使用的 `IndexLoadUnchecked` 用户是紧随的整数 Bin（中间只允许「发射 0 条」的
槽读/常量，以及同组、自己也命中本判据的其它 raw 装载）时，整条元素装载不发，
vreg 别名到元素内存操作数：`orq (base,idx,8), %rax`。raw 装载要求基址已在寄存器、
索引是寄存器/立即数（否则会经 scratch_ptr，两个装载的 scratch 会互相覆盖）；
非 raw 的 data 指针走 scratch，只允许与消费者紧邻。与 R31 `IDX_BIN_MEM`（成对装载）、
`LEN_CMP`、`STG_FWD` 的判据互不重叠。

### 2.3 and_chain 收尾：OR 与装载交错 + 失效旧比较

链块指令搬进头块时，**每搬完一块测试块就立刻发出它的 OR**（保证 load 紧邻 Bin，
2.2 才命中），并跳过随后失效的旧 `cmp`（否则夹在 load 与 OR 之间挡掉相邻判据）。

## 3. 实测

### 3.1 墙钟（pin-min 15 轮，同协议两次跑）

| 指标 | 基线（cb580ee8） | R33 | 变化 |
|---|---|---|---|
| nqueens 墙钟 min | 73.2 ms | **39.6 ms** | **−45.9%** |
| Go 参考 | 64.3 ms | 64.7 ms | — |
| **pa/Go（pin）** | **1.138** | **0.612** | **−0.53** |

旁证（直接 A/B，taskset 绑核 21 轮交替）：81.6 → 45.6 ms（−44.1%）。

### 3.2 callgrind

| 指标 | 基线 | R33 | 变化 |
|---|---|---|---|
| Ir | 171,002,293 | 191,943,627 | **+12.2%** |
| Branches | 31,599,014 | 27,018,141 | −14.5% |
| Bcm | 5,838,299 | **1,842,335** | **−68.5%** |

### 3.3 热循环条数（nqueens `place` 内层，手数 asm）

| 形态 | 每轮条数 |
|---|---|
| 基线（短路链，按首个失败条件分层） | 6 / 13 / 21（71.1% / 12.4% / 8.2% 迭代）+ 成功路径（8.3%，另算） |
| R32 and_chain 合并形态（当时未真正执行） | 21 |
| **R33（仿射指针 + 装载融合）** | **10**（body 6：`movq (cols,iv,8)` / `orq (P1,iv,8)` / `movq %r9,%rax` / `orq (P2)` / `cmpq $0` / `jne`；incr 2：`addq $1,iv` / `addq $-8,P2`；latch 2：`cmpq n` / `jl`） |

### 3.4 asm 变化清单与回退

- 12 个 compare 基准：**只有 nqueens 变化**；其余 11 例逐字节相同。
- 6 个 realistic 基准：**只有 sort_struct 变化**（每次迭代少一条元素装载：
  `movq 16(%rdx),%r8; addq %r8,%r14` → `addq 16(%rdx),%r14`；墙钟 273.3→273.2 ms，噪声内）；
  其余 5 例逐字节相同。
- 合计 18 例里 16 例逐字节不变；2 例变化均为去掉指令的正向形态（nqueens、sort_struct）。
- `PYADAMAS_AND_FUSE=0 PYADAMAS_AFFINE_PTR=0 PYADAMAS_LOAD_BIN_MEM=0`：18 例 asm
  与 `build/lead` **全部逐字节相同**。
- `PYADAMAS_IDX_BIN_MEM=0` 回退 R31 成对装载路径（本轮新单装载路径随之关闭）。

### 3.5 正确性

- 全量 `tests/run_tests.sh`：**绿**（含 module/cache/deps 等）。
- 全量 `tools/difftest.sh`：**736 个用例 / 0 不一致**。
- and_chain 语义修复的最小用例 + 嵌套短路/OR 链用例对拍通过。
- 未跑 ASan：本轮不碰 `runtime/`（只改 opt/后端发射），按 AGENTS.md §3 不需要。

## 4. 负结论 / 未达目标

1. **Ir 目标（171M → <150M）未达成**：171.0M → 191.9M（+12.2%）。原因是 and_chain
   的急切求值在 **91.7% 的失败迭代**上多读两个数组（每轮固定 10 条 vs 基线首个条件
   失败就跳出的 6 条）；省下的是 4.0M 次误预测（−68.5% Bcm）和成功路径的重复下标计算。
   墙钟是端到端结果，Ir 不是本轮目标函数；若后续要把 Ir 压到 150M 以下，需要
   「保留短路 + 无数据相关分支」的另一类变换（例如条件选择而不是急切装载），不是
   继续削减下标。
2. **R32 的 +28~34% 测量作废**：见 §1，那是 fallback 路径的代价，不是合并形态的
   代价；R32 文档 §3 的 21 条/轮对照也因此只对「未被调用的克隆」成立。
3. **仿射指针的通用覆盖未在更多语料上验证**：19 个 benchmark 里只有 nqueens 命中
   （sort_struct 只有装载融合）。判据是保守的（唯一前置/回边、iv 唯一写、缓存槽
   循环内无重载、全部 raw 访问同式），非 raw/带检查访问不参与。
4. **两次 pin 跑分跨窗可比性有限**（loadavg 12.7 vs 23.6）：nqueens 的 CPython 参考
   两窗为 685.3 / 685.9 ms（稳定），故 nqueens 结论可信；其余 11 例 asm 相同、
   结构上不存在回归。

## 5. 开关与缓存键

| 开关 | 默认 | 回退 |
|---|---|---|
| `PYADAMAS_AND_FUSE` | **开**（R32 是 opt-in） | `=0` 逐字节回退 |
| `PYADAMAS_AFFINE_PTR` | **开** | `=0` 逐字节回退（IR 变换 + raw 常量位移） |
| `PYADAMAS_LOAD_BIN_MEM` | **开** | `=0` 逐字节回退 |

三个开关都登记在 `tools/config_registry.def`、进 `src/driver/build_cache.cpp` 缓存键。
`AFFINE_PTR` 依赖 `LIST_PTR` 的缓存槽（后者 =0 时仿射遍同样不跑）；
`LOAD_BIN_MEM` 额外依赖 `IDX_FAST`（默认开，=0 回退旧发射形态）。

## 6. 产物

- `src/opt/affine_ptr.cpp`（新）、`src/opt/detail.h`、`src/opt/opt.cpp`、`src/opt/and_chain.cpp`、
- `src/backend/gen_block.cpp`、`src/backend/call.cpp`、`src/backend/index.cpp`、`src/backend/impl.h`、
- `CMakeLists.txt`、`tools/config_registry.def`、`src/driver/build_cache.cpp`、`docs/index.md`。

## 7. 复现命令

```
# 私有构建（不得用 build/lead 做实验）
cmake -S . -B build/nq11 -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/nq11 -j8

# pin-min
PYADAMAS_BIN=$PWD/build/nq11/pyadamas python3 bench/compare/run_compare.py --pin --pin-rounds 15

# Ir/分支
build/nq11/pyadamas build -O2 bench/compare/nqueens.py -o /tmp/nq && \
  valgrind --tool=callgrind --branch-sim=yes /tmp/nq

# 回退验证
PYADAMAS_AND_FUSE=0 PYADAMAS_AFFINE_PTR=0 PYADAMAS_LOAD_BIN_MEM=0 \
  build/nq11/pyadamas asm -O2 bench/compare/nqueens.py | cmp - <(build/lead/pyadamas asm -O2 bench/compare/nqueens.py)
```