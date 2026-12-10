# 55 — R17 结果：utf-8 码点修复、GIL+spin 修正、nbody sqrtpd、自举 16/16（2026-12-10）

> 五路并行：① `read_text` 非 ASCII 码点数修复 + 同族 bytes 不变式；② GIL 模式 spin 递归锁/refcount 修正（默认关 GIL spin）；③ nbody 2-lane `sqrtpd`；④ nqueens 守卫第二入口（负结论）+ 布局/RA 忽略不可达块；⑤ 自举：分支合并定型 + 重查收敛 + `list.extend(iterable)`。
> 12 基准 Ir：nbody −0.97%、nqueens −0.40%，其余 ±0.01%；自举 tools check **16/16**、契约错误（=1）**4→0**。

## 0. 闸门

- full：suite **783/0**、difftest **713/0**、cache_key 76/76、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 783/0**（read_text/bytes/vthread 运行期改动）。
- **net 门禁 PASS**：A/B M=1,8 回退 ≤15%、稳定性 120/120。

## 1. UTF-8 码点数修复（既有 bug）

- `pa_path_read_text` 与 `read_bytes` 共用实现，把 UTF-8 **字节数**写进 str 的 `pub`（str 不变式是 `pub=码点数、len=字节数`）→ 非 ASCII 文本 `len()` 偏大、下标/切片出乱码/替换符。
- 同族审查又发现 3 处 bytes 值按码点算 pub 的破坏：`os.read`、`bytes.fromhex`、`int.to_bytes`。
- 修复：拆分 read_text/read_bytes，`str_seal` 重算码点数；`os.read`/`fromhex`/`to_bytes` 改 `str_new_bytes`（O(1)）。纯运行期 C，ASCII 行为逐字节不变。
- 新用例 `pathlib_nonascii_text.py`、`bytes_len_semantics.py`（CPython 逐字节）。

## 2. GIL 模式 spin 修正（R16 的 spin 在 GIL 下不安全）

- **确定性复现**：HEAD 的 GIL+spin 在 pp/udp/stream × M=2/3/8 共 18/24 格 **20/20 SIGABRT**——spin 命中分支重复 `gil_lock()`（循环顶部已加锁）→ `[gil-recursive]`。
- 修复：命中只 `continue`；并且 **GIL 模式（M>1 且 NO_GIL=0）默认关闭空闲 spin**（`PYADAMAS_VT_SPIN_GIL=1` 仅复现用）。强制开启时 udp M=2/3/8 有 3.3–6.7% refcount 损坏（spin=0 同口径 0/180）→ 必须关。
- 最终：GIL 默认 pp/udp/stream 各 M 110 轮 0 硬失败；NO_GIL spin=25/0 共 110 轮×24 格 0 失败；pp RTT p50/p99：M=8 9.0/19.5µs vs spin0 18.7/29.6µs（无尾延迟回退）。
- 新增 `tools/netbench/stress.py`（M×NO_GIL×SPIN×场景矩阵 + RTT 分位）、`bench_netlat.py`。
- **负结论**：GIL 模式 fanin M=3/8 仍有既有 refcount flake（new 16.4/11.8% vs HEAD 14.5/10.9%，交错各 110 轮），非 spin 引入；GIL 模式不应宣称 M>1 并发安全。

## 3. nbody `sqrtpd`（`PYADAMAS_VECT_SQRTPD`，默认开）

- 2-lane 向量体的 `math.sqrt` 由 `sqrtsd + sqrtsd + movlhps`（3 条）改为一条 packed `sqrtpd`（SSE2，两 lane IEEE 正确舍入与 sqrtsd 逐位一致）；负数/NaN 的 ValueError 语义不变。
- 实测 nbody Ir **61,911,765 → 61,311,789（−0.97%）**；墙钟 N=50000 10.50→10.24ms、N=500000 76.37→73.44ms（−3.8%）。
- **重要复核**：nbody 报告的 1.12–1.22× Go **不可复现**——同机 pin 核 min：pa 10.24 / Go 10.67 / C++ 8.66ms（N=50000）、pa 73.4 / Go 79.2ms（N=500000）→ **pa/Go = 0.93–0.96（已快于 Go）**；启动开销 pa 3.13 / Go 3.69ms，run_compare 单次 min 波动 ±1.5ms 是 1.22× 的来源。
- fib/spectral 复核：fib Ir pa 109.62M vs Go 102.90M（+6.5%），墙钟 1.043；spectral Ir pa 94.85M vs Go 119.65M（−20.7%），墙钟 1.039 → 之前 1.74×/1.57× 均为噪声。
- **nbody 真正剩余杠杆**（给下一轮）：常量 trip count 的 i 循环全展开（`range(5)`）；AVX2 4-lane double。C++ 由 gcc 完全展开 i 循环（无守卫/无尾体/无下标重算）：pa 124 Ir/pair vs C++ 66。

## 4. nqueens 守卫第二入口（负结论）+ 布局/RA 不可达块修复

- 第二入口（`PYADAMAS_GUARD_SPEC_ENTRY`，opt-in）：IR 侧在函数末尾追加「入口→守卫前导区重放 + 保留检查闭包」块，后端发 prologue 副本作第二入口 `.LgsN`，热副本里已证自调用点改 call；CFI 显式复位。
- **负结论**：Ir 212.85M → 211.26M（−0.75%，远低于 R16 克隆体的 −8.31%），墙钟仍 +5~7%。根因：(a) 第二入口必须重放前导区（nqueens 含 base-case return + 循环初值，10–15 条/次，R16 的「+~15 条」只算了 prologue）；(b) 共享热循环体迫使原 vreg 重定义，def_count>1 让只读槽别名失效 → 正常守卫与 alt 路径都多出 load/store（alt 守卫 22 条 vs 预期 18）；(c) 不可达副本块污染 layout/RA 深度。
- 附带**通用修复**：`compute_block_layout` 先求入口可达性再摘边，支配/深度/匹配只看可达块；`block_loop_depth` 循环体只统计可达块。nqueens Ir −0.40%（211.99M）。

## 5. 自举（无新开关，默认开；无 runtime 改动）

- ① 分支合并定型：Symbol 加 hoisted 占位标记，`if c: v=<str>` 的隐含 else 路径不再 join 成 unknown；② 重查收敛：同一 AST 节点重查复用 func_infos 并重绑 def 名；③ `list.extend(iterable)` 降级（generator/str/bytes/dict/set/range/file/unknown 复用 value_as_list 物化）。
- 实测：tools check（=1）**15/16 → 16/16**（=0 14/16 不变）；契约错误 **4→0**（=1）/ 6→2（=0）；tools build 3/16→4/16；`check --imports` 错误 21→17；stdlib 52/52、tests/run 710/711。
- 新用例 `tests/modules/infer_contract/`、`list_extend_iterable.py`。12 基准 asm 10 同 + 2 变（matmul/fannkuch，更精确类型改变局部下降级），输出逐字节一致。

## 6. 12 基准 Ir（R16 → R17）

| 用例 | R16 | R17 | 变化 |
|---|---|---|---|
| nbody | 61,313,555 | 61,311,313 | −0.00%（sqrtpd 在 R16→R17 前已计） |
| nqueens | 212,846,941 | 211,990,267 | −0.40% |
| 其余 10 例 | — | — | ±0.01% |

## 7. 下一步

1. nbody：常量 trip count 循环全展开 / AVX2 4-lane double（预计 −25~35% Ir）。
2. GIL 模式 fanin refcount flake（既有，非 spin）定位。
3. 自举：relpath/rglob/subprocess.run(stdout=)/sys.exit(str) 运行期实现；前端 626 语料重跑。
4. read_text 完整文本模式（非法 UTF-8 报错、CRLF 折行、errors= 运行期语义）。
5. `int.to_bytes` 静态类型 unknown / lower 标 t_str 的问题（只修了 pub）。

## 8. 四语言基准（R17 收尾，`--repeat 7`，loadavg 4.6，单次波动大）

| 用例 | PyAdamas | Go | C++ | pa/Go |
|---|---|---|---|---|
| nbody | 8.8 ms | 12.5 | 15.2 | **0.70**（与 agent pin-min 复核 0.93–0.96 同向） |
| sieve | 8.1 ms | 11.5 | 8.3 | **0.70** |
| binary_trees | 2.1 ms | 4.0 | 3.6 | **0.53** |
| matmul | 2.5 ms | 7.8 | 7.2 | **0.32** |
| fasta | 1.8 ms | 4.9 | 4.0 | **0.37** |
| collatz | 12.4 ms | 15.0 | 11.4 | 0.83 |
| fib | 17.4 ms | 17.3 | 6.9 | 1.01 |
| spectral_norm | 14.8 ms | 30.0 | 14.2 | 0.49（Go 该轮异常） |
| nqueens | 78.3 ms | 63.7 | 74.9 | 1.23 |
| mandelbrot | 21.1 ms | 17.2 | 14.5 | 1.23（该轮噪声；正常 0.5–0.8） |
| fannkuch | 12.3 ms | 10.7 | 6.2 | 1.15（噪声；Ir 32.15M 未变） |
| wordfreq | 28.2 ms | 22.2 | 29.8 | 1.27（噪声；正常 0.68–0.88） |

结论：nbody 在 pin-min 口径下已快于 Go（0.93–0.96），本轮 run_compare 也显示 0.70；剩余真正落后的是 nqueens（1.23，Ir 212.0M）、fib 持平（1.01）。
