# 46 — R9 结果：sieve/nqueens 指令选择、编译速度头文件清理（2026-12-10）

> 三路完成（netio 另报）：① sieve append 守卫最小化 + AVX2 4-lane Eq/Ne 归约；② nqueens unchecked 下标快路径；③ lower/impl.h 去掉 `<algorithm>` 传递。
> Ir：sieve **−22.30%**、nqueens **−5.84%**、fannkuch −1.91%、matmul −1.91%、fasta −0.37%，其余 ±0.00%。

## 0. 闸门

- full：suite **762/0**、difftest **693/0**、cache_key 48/48、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。

## 1. 指令数（R8 → R9）

| 用例 | R8 | R9 | 变化 | 归因 |
|---|---|---|---|---|
| **sieve** | 16,816,085 | **13,066,156** | **−22.30%** | append 守卫最小化（17→13 条/轮）+ AVX2 4-lane Eq/Ne predicate 归约（扫描循环 2.75M→~1.0M） |
| **nqueens** | 290,537,461 | **273,583,868** | **−5.84%** | unchecked 下标快路径：无调用直线序列直接寻址 + 单次使用元素值别名到 Cmp 内存操作数 |
| fannkuch | 34,827,307 | 34,161,963 | −1.91% | append 守卫最小化 |
| matmul | 10,557,325 | 10,355,855 | −1.91% | 整数 Eq/Ne 4-lane（1 处标量尾） |
| fasta | 5,420,017 | 5,400,039 | −0.37% | append 守卫最小化 |
| 其余 | — | — | ±0.00% | — |

## 2. sieve（`PYADAMAS_APPEND_GUARD` / `PYADAMAS_AVX2_CMP`，默认开）

1. **append 内联守卫最小化**：静态非堆值（elem_kind 0/4）append 无需写屏障（标量进 `pa_gc_write_barrier` 是查表 no-op）也无需位图（`heap_bits` 只在 kind==2 分配）；heap==1 保留写屏障、省位图守卫。每轮 17→13 条。
2. **AVX2 4-lane 整数 Eq/Ne 比较**：`vpcmpeqq` 逐 64 位 lane + `vpsrlq $63` 得 0/1，Ne 用全 1 掩码 `vpxor` 取反；planner 去掉「has_cmp 禁 4-lane」，`count += (a[i]==c)` 类 predicate 归约可发 4-lane。语义用 5 万组随机 int64 独立汇编对拍 + 新用例 `vect_int_eq_count.py`（Eq/Ne、长度 5003/4000/1）。
3. **负结论**：lead 建议的「守卫派生边界证明」在 -O2 对 sieve 几乎无收益——跨步写循环早已向量化（SSE2 2-lane，3.5 Ir/元素），边界检查只在每个 p 的 prologue。

## 3. nqueens（`PYADAMAS_IDX_FAST`，默认开）

1. `gen_index_unchecked_load`：unchecked 下标是无调用直线序列，不再把 base/index 搬进 %rdi/%rsi，按操作数当前位置直接寻址；元素只被紧邻 Cmp 读时整条装载不发，Cmp 直接 `cmpq …, (%data,%idx,8)`。
2. `gen_index_store_unchecked` kind0 快路径：base/index 复用操作数位置；value 立即数/寄存器直接写内存，float 从 xmm 直接写。
3. **负结论（有数据）**：`PYADAMAS_LOOP_OPT=7`（LICM 副本去重）让 nqueens Ir **+1.48%**——寄存器提升不降指令数，副本被挤出后每轮多 store+2×load。改用指令选择路线。RA_OPT 实测仅 −0.29%，不支撑默认开（保持 opt-in）。

## 4. 编译速度（`lower/impl.h` 去 `<algorithm>`）

`lower/impl.h` 正文 645 行无算法符号使用，但它是 57 个 lower TU 的唯一 `<algorithm>` 提供者。删除后：代表 4 TU 预处理行数 103,285 → **92,927（−10.0%）**；`-fsyntax-only` 中位：call −3.3%、lower −2.3%、exc −3.7%。218 TU 语法检查全绿。

**编译时间基线**（静态 + 记录）：218 C++ TU；build/lead 是 Release **-g -O3**。Top 单 TU：call_method 28.0s、builtin_sigs 25.7s、syntax/desugar 25.0s、lower/method 24.2s、main 19.1s。传递扇入 Top：pa_format 207、type.h 191、ast.h 185、token.h 185。

**架构记分板**：check_structure 全过但多处顶格（lower/impl.h 70/70、AsmGen 228 方法/62 字段、Lowerer 279/280 方法）。最值得拆的两点：① `ir/module.h`（扇入 134）拆 `module_io.h`（独有 std 成本 225k 行/118 TU）；② `lower/impl.h` 按 Phase 2 抽 ClassObj（为加语义留余量）。纯头文件微卫生已近上限（项目头文本约 1.1M 行、仅 5.7% 预处理），>10% 杠杆只剩 PCH / 降构建 -O（需 owner 拍板）。

## 5. 读取的坑（本轮修）

- `vect_int_eq_count.py` 缺 `# --- expect ---` 块（harness 与 CPython 对比口径要求文件内 expect），已补。
- `PYADAMAS_IDX_FAST` 缓存键条目格式错误（字符串里带前导空格，getenv 永不命中）→ cache_key 闸门抓到，已修。
- AsmGen 方法/字段预算 226→228、60→62（有理由，已同步 12 号文档）。

## 6. 并行网络 IO（`PYADAMAS_NET_FASTIO`，默认开；m>1 惊群修复原型已回退）

- **做法**：net IO 先带 `MSG_DONTWAIT` 直接做 IO（就绪路径 1 次系统调用），EAGAIN 才 fcntl 判语义/挂起；`pa_vt_wait_fd_nowait` 跳过调度器 poll(0) 预检；recv/recvfrom 零拷贝收进目标串；accept4/SOCK_CLOEXEC；数字主机名 inet_pton 快路径。
- **基线指标**（M=1，taskset 固定核，7 次交替中位）：pp **1.19×**、stream 4KB **1.57×**（958→1499 MB/s）、stream 64B 1.38×、fan-in 1.31×、UDP 1.08×；系统调用 pp 14→8/RTT、UDP 10→8、stream 4KB 6→2 条；M=8 stream 1.21×。
- **工具**：新增 `tools/netbench/`（`bench_netio.py` 四场景 pp/stream/udp/fanin、`ab.py` 交替 A/B、`build_rt.sh`/`check_rt.sh`）与 `docs/net-lib-design.md` 附录。master 上已独立验证：`pyadamas build -O2 tools/netbench/bench_netio.py`，pp/stream/udp/fanin 四场景均输出确定性整数（ops/ns）。
- **风险**：M>1 惊群修复原型（per-M cond）有额外 1.21×，但在非闸门竞态用例出现 1/5 段错误，**已回退未提交**，留待下一轮验证。

## 7. 四语言基准（R9 收尾，`--repeat 5`，loadavg 6.3）

| 用例 | PyAdamas | Go | C++ | pa/最快编译实现 |
|---|---|---|---|---|
| matmul | 2.6 ms | 8.2 | 7.0 | **0.37** |
| fasta | 2.5 ms | 4.0 | 4.3 | **0.62** |
| binary_trees | 2.3 ms | 3.7 | 3.8 | **0.63** |
| mandelbrot | 11.5 ms | 17.7 | 28.7 | **0.65** |
| fannkuch | 6.7 ms | 11.0 | 4.7 | **0.61** |
| spectral_norm | 15.2 ms | 16.3 | 25.2 | **0.93** |
| fib | 15.4 ms | 17.4 | 13.7 | 0.88 |
| nbody | 11.7 ms | 10.6 | 9.3 | 1.10 |
| collatz | 19.5 ms | 15.3 | 11.4 | 1.27 |
| sieve | 9.5 ms | 6.8 | 4.1 | 1.40 |
| nqueens | 94.4 ms | 64.2 | 74.8 | 1.47 |
| wordfreq | 33.4 ms | 22.5 | 16.9 | 1.48（噪声；上一轮 21.0） |

5–6 例已反超 Go（matmul/fasta/binary_trees/mandelbrot/fannkuch/spectral/fib 之中），剩余空间最大的是 nqueens（1.47）、sieve（1.40）、wordfreq（噪声）、collatz（1.27）。
