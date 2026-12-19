# 60 — R21 结果：queue_sim 1.76×、nbody SLP、M>1 发送聚合、自举 12/16（2026-12-10）

> 五路：① queue_sim：常数取模乘模逆融合 + 单段释放（Ir −13.6%，pa/Go 2.15→1.76）；② nbody 组件轴 SLP（Ir −6.17%）；③ M>1 每 vthread 私有发送聚合 + 接收批量（stream M=2 10.12×）；④ 自举 f-string Path/容器 + 洞克隆（tools build 10→12/16）；⑤ 构建构成复核 + PCH 复评。

## 0. 闸门

- full：suite **800/0**、difftest **730/0**、cache_key PASS、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 800/0**；**net 门禁 PASS**（A/B ≤15%、稳定性 120/120）。

## 1. queue_sim：乘模逆融合 + 单段释放（Ir −13.6%，pa/Go 2.15→1.76）

- 后端 `INT_TESTFUSE` 扩展：`(x % d) ==/!= 0`（d>1 奇数、x 非负）的 Bin+Cmp+Branch 三条融合成「乘模逆 inv=d⁻¹ mod 2⁶⁴ + 无符号 ≤ bound」判整除（4 ALU+1 跳，原 13 条）；block.cpp 两段融合合一（1203→1187 行）。`IDX_FAST` 扩展：常量下标直接折基址位移。
- 运行期：导出 `pa_rc_dec_heap_slice_fast`，B2 自后缀收缩内联判定后直调单段释放（省一层序言/callee-save/范围检查，988k 次/程序）；kind/marked 相邻字节合成一次 16 位比较；区间合法性改两次无符号比较。
- 实测：queue_sim Ir **570.33M → 492.57M（−13.63%）**；墙钟 66.16→**54.26ms（−18.0%）**，**pa/Go 2.15→1.76**（Go 30.84ms）。12 经典 Ir ±0.00%，realistic 其余不退化。
- 负结论：`pending[head]` 的 3 条边界检查需新的循环长度不变分析（估 −20M，风险高未做）；元组释放每元素仍 ~43 Ir（独立 RC kind 可再削 ~25M 但动 kind ABI/GC/缓存键）。

## 2. nbody：组件轴 SLP（`PYADAMAS_VECT_SLP`，默认开）

- 向量化 lane 轴从「循环迭代」换成「组件偏移轴」：相邻两条结构相同、只有元素偏移差 1 的语句合成一条 2-lane packed 操作（相邻地址 movupd + packed 算术），常量 trip/起点时整个循环展开。判据全 IR 结构（仿射族唯一、表达式逐节点同构、发射序相邻、lane1 读偏移≠lane0 写偏移）。
- 实测：nbody Ir **42,167,175 → 39,567,194（−6.17%）**，posupd **133→81 Ir/step（−39%）**；墙钟 8.57→8.29ms（−3.3%）；其余 17 基准 asm 逐字节相同。
- 负结论：AVX-512 masked gather/scatter 因 Cascade Lake uop 成本判负；j 循环 SLP 化估每 j≈49 vs 当前 47.5 判负。

## 3. 网络：M>1 每 vthread 私有发送聚合

- 缓冲归属从「全局 per-fd」改为**产生数据的 vthread 私有**（`PaVt.net_sbuf`；vthread 钉 home M、同一时刻单处运行 → 无锁、无跨 M 共享）→ 构造上排除「对端在别的核等用户态缓冲字节」的饿死窗口；8KB 起倍增、上限 256KB（M=1 保持 64KB）；冲刷点与 R20 一致 + `vt_abandon/vt_destroy` 兜底。
- 实测（gate.py，loadavg 6.3）：stream-8B M=2/8 **10.12×/4.98×**、64B **9.35×/7.58×**、4KB **2.48×/1.91×**；CPU 时间 64B M=2 **9.24×**、4KB M=2 2.25×；M=1 0.99–1.02×；pp/udp/fanin M>1 0.94–1.07×（噪声）。syscall（stream-4KB M=2）**39959→1266（−96.8%）**；`SNDBUF=0` M=2 ≈ 基线。
- 稳定性：4 场景×M=1/3/8×100 轮 **1198/1200**（2 次既有 udp-8p M>1 flake）；最终代码三场景 900/900。~~**发现既有 M>1 挂死**~~（多轮 socketpair 相位 + 主线程 recv 到 EOF）——**R22 更正：该挂死是用例 `net_mt_stream` 第 3 段先 join 后 recv 的自身死锁，非运行期缺陷**（sender 写 100KB 超过 socketpair skb 容量，主线程在 join 上无人读 → 互等；M=1 同样复现）。证据与修复见 `docs/arch/61-r22-mt-hang-rootcause.md`。

## 4. 自举：tools build 10/16 → 12/16

- f-string 值分派补 Path（PathStr→FmtStr）与 list/dict/set/bytes（repr）；`open()` 路径 unknown 走 `pa_any_path_str`（os.fspath 语义）；未标注形参单态回填改为 `clone_holes`（共享洞被别的调用点反向改写实参类型的根因）。
- 实测：tools build **12/16**（audit_dict_writes、codon_cmp 可编）；gen_config_registry codegen 错误 **17→4**；tools check 16/16；stdlib 53/53；suite 798/0、difftest 728/0。
- 负结论：rebench 的「未标注变量换表示」守卫不能只改判据（试改后运行期静默错值/段错误）→ 需流敏感表示/槽重定型，判负归档；audit_dict_writes 运行期 `--selftest` 仍挂（tuple 作 dict 键在基线同样坏，预存在缺口）。

## 5. 构建速度：构成复核 + PCH 复评（负结论/机会）

- clean build（/tmp 私有，wall 202.1s、CPU 1613.3s）：C++ TU 223 个占 **87.3%**；TU 中位 4.63s、Top10 仅 15.9%、Top50 49.0% → **拆 TU 无收益**。
- 单 TU：语法 **41.3%**（模板实例化 20.9%）、opt+gen **54.3%**（cg_expand 40.8%、IPA 11.0%）；include 展开 20.67M 行 **93.0% 来自 std**，预处理仅占 1.3% → **头削减类改动上限 <1%**。
- PCH 复评（同窗口配对 J=8）：墙钟 **−3.3% / −4.9%**、C++ TU CPU **−7.8% / −9.6%**；R11「J=8 +42%」结论作废；PCH 仍默认 OFF（项目头一改整份 .gch 失效 + ccache 互斥）。
- **thin-LTO 判负**：GCC 15.2 无 `-flto=thin`；`-flto=auto` 全量构建 CPU **+66%**、链接 0.5→40.8s、不守 -j8（实测并发 13–15）→ 不采用。
- 机会（已量化未做）：runtime 的 ASan/debug 两变体每次 clean build 都编，占 **8.4%**（≈16s@J=8），可改按需 target。

## 6. 12 基准 Ir（R20 → R21）

| 用例 | R20 | R21 | 变化 |
|---|---|---|---|
| nbody | 42,168,912 | **39,567,162** | **−6.17%**（组件轴 SLP） |
| 其余 11 例 | — | — | +0.00~0.18%（**asm 逐字节相同**；差值来自运行期启动路径，非 codegen） |

## 7. 真实负载 Ir（R20 → R21）

| 用例 | R20 | R21 |
|---|---|---|
| queue_sim | 570.3M | **492.6M（−13.6%）** |
| sort_struct | 1,071.4M | 1,057.7M（−1.3%） |
| dict_wordfreq / obj_dispatch / rec_memo / str_build | 1.100G / 1.515G / 1.782G / 0.802G | 1.0995G / 1.515G / 1.782G / 0.802G |

## 8. 四语言基准（R21 收尾，`--repeat 7`，loadavg 4.5）

| 用例 | PyAdamas | Go | C++ | pa/Go |
|---|---|---|---|---|
| matmul | 2.5 ms | 8.8 | 6.3 | **0.28** |
| binary_trees | 2.1 ms | 4.2 | 3.5 | **0.50** |
| fasta | 2.0 ms | 3.9 | 4.1 | **0.51** |
| mandelbrot | 11.6 ms | 16.8 | 14.0 | **0.69** |
| nbody | 9.6 ms | 19.7 | 9.6 | **0.49** |
| collatz | 13.5 ms | 26.8 | 13.6 | **0.50** |
| wordfreq | 27.7 ms | 29.8 | 28.1 | 0.93 |
| nqueens | 90.3 ms | 63.7 | 62.0 | 1.42（该轮噪声；pin-min 77.5） |
| spectral_norm | 23.3 ms | 15.5 | 13.4 | 1.50（该轮噪声；安静窗口 13.1） |
| sieve | 9.4 ms | 7.3 | 7.4 | 1.28（噪声） |
| fannkuch | 14.0 ms | 9.9 | 5.7 | 2.48（噪声） |
| fib | 17.4 ms | 17.1 | 7.0 | 2.48（Ir 未变） |

realistic（R21）：queue_sim **1.76**（Go 30.84ms）、sort_struct 0.79、rec_memo 0.61、obj_dispatch 1.09、dict_wordfreq 1.11、str_build 2.20。

## 9. 下一步

1. queue_sim 1.76：`pending[head]` 循环长度不变分析（−20M）、独立 RC kind 削元组释放（−25M）、`t%7` mulhi-only 魔数（−7M）。
2. 自举 → 13+/16：gen_config_registry 余 4 条（Path 作值、动态方法 kwargs）。
3. 既有 M>1 poll 挂死（socketpair 相位 + 主线程 recv EOF）定位。
4. 构建：runtime ASan/debug 变体按需 target（−8.4% clean build）；thunk/头依赖。
5. 12 基准墙钟噪声治理：统一 pin-min 口径写进 bench 脚本，避免 run_compare 单次 min 波动误导。
