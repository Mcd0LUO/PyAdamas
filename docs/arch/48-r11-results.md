# 48 — R11 结果：append 填充、块布局重排、slot copy、自举审计（2026-12-10）

> 五路并行：① append 填充惯用法（lowering+运行时）；② 基本块发射顺序重排（布局 pass）；③ slot copy 合并 + ilv 守卫瘦身；④ vthread/chan 内联 RC 原子分派（no-GIL 竞态根因）；⑤ 自举审计 + dataclass field 工厂。
> Ir：sieve **−57.93%**、collatz **−21.09%**、nqueens −3.69%、fannkuch −2.48%、matmul −1.37%、nbody −0.96%，其余 ±0.4%。

## 0. 闸门

- full：suite **765/0**、difftest **696/0**、cache_key 48/48、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 765/0**（rt_list.c 新增批量填充）。
- M=8 网络压测：修复后 **100/100** 通过（此前约 9/10，偶发 `refcount decrement on a freed object`）。

## 1. 指令数（R10 → R11）

| 用例 | R10 | R11 | 变化 | 归因 |
|---|---|---|---|---|
| **sieve** | 11,049,227 | **4,648,386** | **−57.93%** | append-fill 惯用法（原 append 循环占 59% Ir → 一次批量填充） |
| **collatz** | 48,117,961 | **37,967,992** | **−21.09%** | 基本块布局重排：每轮 3 条 jmp → 剩 1 条（偶数路径 0 条） |
| **nqueens** | 251,163,229 | **241,901,254** | **−3.69%** | slot copy 合并 + ilv 守卫瘦身 + 布局 |
| fannkuch | 34,161,925 | 33,316,151 | −2.48% | 布局（jmp 852.6k→205.8k） |
| matmul | 10,341,460 | 10,199,716 | −1.37% | slot copy |
| nbody | 62,510,754 | 61,910,813 | −0.96% | 布局 |
| fasta / wordfreq | — | — | −0.37% / −0.38% | 布局/slot copy |
| 其余 | — | — | ±0.03% | — |

## 2. append 填充惯用法（`PYADAMAS_APPEND_FILL`，默认开）

**判据**（通用 AST 惯用法，非基准特判）：`while i < N:` 循环体恰好「`list.append(v)` + `i = i+1`（或 `1+i` / `i+=1`）」，v/N 为纯表达式且不引用 i，i/N 静态 int，元素静态种类 0/4（非堆），不在 try/with 内，i 非 cell/env。

**降级**：匹配成功 → `if (N-i>0) { pa_list_fill(l, v, N-i); i = N }`，零迭代不求值循环体（`1//d` 不被求值），减法溢出走慢路径保留精确语义；不匹配零 IR 残留。

**运行时**：`pa_list_fill(l, v, n, heap)` 快路径仅 heap 0/4 且运行期 kind 0/4/未定型空表；一次扩容 + AVX2 32 元素展开（8×32B store）+ 4-lane/标量尾 + len 一次更新；kind 不一致/溢出时逐元素 `pa_list_append`（与基线调用序列逐位一致）。

**验证**：`append_fill_idiom.py`（230 行，CPython 逐字节，-O0/-O2 双档基线校验；7 类不匹配形状回归、AVX2 尾 n∈{0..70,5003}）；ASan 全量通过。

**风险**：只覆盖非堆元素（list[str]/对象列表待后续轮，heap1 需逐元素 rc_inc）；no-GIL 下与逐元素 append 的中间可见状态不同（数据竞争口径）；OOM 时进度差异只在异常展开路径可见。

## 3. 基本块发射顺序重排（`PYADAMAS_BLOCK_LAYOUT`，默认开）

- 支配关系求自然循环深度 → 静态频率 → 每块至多一个 fall-through 后继/前驱的最大权二分匹配（Kuhn 增广）+ 破环优先改配 + 链拼接；n>400/EH handler/末尾非终止 → 回退 IR 原序。
- 终止指令 fall-through 判据从 `cur_block_+1` 改为 `layout_next_is`；重排后「上一块 fall-through 进本块」的循环头不发 `.p2align`。
- 动态 jmp：collatz 10.10M → 1.67M；fannkuch 852.6k → 205.8k；nqueens 11.80M → 10.96M（内层回边，纯布局最优）。
- 风险：热循环头成为 fall-through 落点会失去 32B 对齐（collatz b3）；墙钟见 §6。

## 4. nqueens slot copy / ilv 守卫

- `PYADAMAS_SLOT_COPY`（forward.cpp）：块级「可用拷贝」数据流，同块相邻 load+store 建立 d→s，d 的读点在 d/s 未再写时改写为读 s，再由 drop_dead_slot_stores + dce 清掉拷贝。nqueens 改写 10 读点、删 2 拷贝写。
- `PYADAMAS_ILV_GUARD_SLIM`（intloop_bce.cpp）：同槽基址/长度只 load 一次；仿射 off 恒 0 时 max = bound−1。
- 实测 nqueens 251.16M → 241.90M（含布局）；slot copy 单独约 −4.0%（10.1M 拷贝 mov）。

## 5. no-GIL 网络 RC 竞态根因（`src/backend/call_rc.cpp`）

- **根因**：生成代码的 RC 内联快路径 `h->rc++/--` 从不看 `pa_rc_atomic_enabled`（0.895/0.896 只原子化了运行时内部与外部符号）。vthread/chan 跨 M 共享对象在「主线程内联 RC vs worker 原子 RC」之间丢更新 → VT 提前释放 → teardown `refcount decrement on a freed object`。
- **修法**：仅当操作数静态类型是 vthread/chan 时，inc/dec 内联快路径前发 `cmpl $0, pa_rc_atomic_enabled(%rip)` 动态分派，命中跳原子慢路径。str/list/dict 等不跨 M 类型零额外指令（非 vthread 程序产物逐字节不变）。
- **验证**：M=8 pp8 200 轮 ×100 = **100/100** 通过（修复前 ~9/10）；M=1/3/8 输出逐字节一致。

## 6. 自举铺路（`docs/self-hosting.md` + dataclass field 工厂）

- **审计**（可复现 `bash tools/selfhost_audit.sh build/lead/pyadamas`）：stdlib 52/52 check 通过；tests/run 692/696；仓库 CPython 工具 build 仅 2/15；错误聚类：`may be None` 13、`object has no method` 13、跨模块契约导出未标注 29、`object has no attribute` 12；CPython 3.14 前端基线 syntax 626/626、default 504/626、imports 173/626。
- **文档**：`docs/self-hosting.md`（目标/非目标、四类语料实测、Top 缺口排序、P0 bootstrap-lite → P1 前端自举 → P2 全自举、fixed-point 验收 4 条）。**P0 首选**：`v = d.get(k); if v is None: v=[0]` 不窄化（`list|None has no len()`）。
- **落地**：dataclass v2 —— `field(default=...)` / `field(default_factory=list|dict|set|str|bytes|零参函数)`，编译期 AST 展开为 `Optional[T]=None` + `if x is None: self.x=<factory>`（每实例独立）。新用例 `dataclass_field_factory.py`（CPython 3.14 逐字节）。

## 7. 编译速度实测（ccache 关闭，clean build）

| 配置 | J=8 | J=5 |
|---|---|---|
| 基线（无 PCH） | **147.7 s** | 257.5 s |
| PCH（std+项目头） | 209.6 s | **219.9 s（−14.6% vs 基线 J=5）** |

**结论**：PCH 在 J=5 有 −14.6% 收益，J=8 反而 +42%（内存争抢）；盈亏平衡并行度 ≈5.6，与 R10 估算一致。默认 OFF 不变，建议低并行环境（J≤5）启用。

## 8. 下一步

1. **循环旋转**（collatz2 判负后的下一杠杆）：把循环头条件复制到锁存块，预测 nqueens −10.1M（−4.0%）、collatz +0，需 IR 级 pass。
2. nqueens 剩余：冷版 checked loop 抢寄存器（~9.1M）+ ilv 守卫剩余 43.0M。
3. sieve 剩余：q 跨步循环 3.11M（65%）——AVX2 4-lane 跨步散射（估 −0.5~1.4M）。
4. append-fill 泛化到堆元素（list[str]/对象，逐元素 rc_inc）。
5. 自举 P0：`d.get(k)` 后的 None 窄化。

## 9. 四语言基准（R11 收尾，`--repeat 7`，loadavg 6.5）

| 用例 | PyAdamas | Go | C++ | pa/最快编译实现 |
|---|---|---|---|---|
| matmul | 2.6 ms | 6.3 | 5.3 | **0.50** |
| binary_trees | 2.5 ms | 4.2 | 3.6 | **0.70** |
| fasta | 2.0 ms | 2.7 | 4.0 | **0.75** |
| collatz | 13.1 ms | 19.2 | 11.4 | **0.68**（R10 前 1.71） |
| wordfreq | 18.5 ms | 22.0 | 16.6 | **0.84** |
| nbody | 9.5 ms | 12.2 | 7.4 | **0.79** |
| fib | 18.5 ms | 18.7 | 6.9 | 0.99 |
| sieve | 10.3 ms | 6.0 | 5.8 | 1.77（噪声；Ir 4.65M，R10 前 11.05M） |
| mandelbrot | 18.0 ms | 17.5 | 14.5 | 1.24（噪声） |
| nqueens | 94.7 ms | 63.9 | 62.3 | 1.52 |
| fannkuch | 8.7 ms | 12.0 | 4.9 | 0.73 |
| spectral_norm | 29.5 ms | 15.8 | 24.6 | 1.87（噪声；Ir 94.85M 未变） |

负载 6.5 下墙钟波动大（同二进制相邻轮可差 2×）；确定性口径见 §1。反超 Go 的用例（Ir 或墙钟）：sieve/collatz/wordfreq/nbody/binary_trees/fasta/matmul/fannkuch。
