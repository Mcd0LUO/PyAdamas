# 59 — R20 结果：stream 发送聚合、queue_sim −27.9%、nbody 奇尾标量、自举 10/16（2026-12-10）

> 五路：① stream 发送侧跨调用聚合（8B 10.7× / 4KB 2.1×）；② queue_sim：borrow×B2 后缀收缩 + 批量释放热路径（Ir −27.9%，pa/Go 2.13）；③ nbody 向量奇尾改单 lane 标量体（Ir −8.17%）；④ 自举 9→10/16（asdict/json 动态/in on unknown）；⑤ 编译器自身 `-g` 默认关 + opt-in。

## 0. 闸门

- full：suite **797/0**、difftest **727/0**、cache_key PASS、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 797/0**（rt_core/rt_list/rt_net/rt_json/rt_class 改动）；**net 门禁 PASS**（A/B ≤15%、稳定性 120/120）。

## 1. stream 发送侧跨调用聚合（`PYADAMAS_NET_SNDBUF`，默认开）

- per-fd 私有发送缓冲 8KB→64KB；**突发检测**保证第一条 send_all 直发（ping-pong 零聚合开销）；冲刷点=满/同 fd 直发/close/shutdown/set_nonblocking/recv·recvfrom·wait 入口/vthread 挂起与退出。仅 M=1+vthread+net 自建阻塞 stream fd 启用（M>1 不用，避免跨核饿死）。
- 实测：stream 墙钟 pair_x **8B 10.70×、64B 12.05×、4KB 2.12×**（4KB 43.37→20.54ms，**3988 MB/s**）；syscall stroke：stream-8B 40889→**3270（−92%）**、4KB 23357→4249（−82%）；pp/udp/fanin 不退化；4 场景×100 轮 M=1 400/400 零失败。

## 2. queue_sim：borrow × B2 后缀收缩 + 批量释放（Ir −27.9%，pa/Go 2.91→2.13）

- **根因**：`ListSelfSuffix` 未入 `classify_rt`（→Bad，simulate 整函数跳过借用）；根校验只允许 Len/IndexLoad 消费根容器，队列形态的 append（只增）/self_suffix（原地收缩）被当普通突变拒掉。
- 修法：`ListSelfSuffix` 归 `ListMut`；根校验放行「接收者=根本身」的 append/extend/self_suffix；新增 shrink liveness（fail-closed：收缩后先 LoadSlot 借用槽即拒；handler/全局根拒）；新增 `build_reach()` 并修支配集迭代（B2 留下的死块污染根实写计数——既有 latent bug）。
- 第二段：`list_inline_pool_put` always_inline、抽 `rc_dec_heap_slice_fast` + `pa_rc_dec_heap_batch_ranges`（self_suffix 两段释放一次调用/一次模式检查）。
- 实测：queue_sim Ir **791.04M → 570.33M（−27.90%）**；墙钟 87.2→**63.8ms（−26.8%）**，同窗 Go 29.9 → **pa/Go 2.13**（原 2.91）。realistic 其余 5 例不退化；12 经典 Ir 不变。新用例 `borrow_shrink_queue.py`/`borrow_shrink_uaf.py`。

## 3. nbody：向量循环奇尾改单 lane 标量体（`PYADAMAS_VECT_TAIL_SCALAR`，默认开）

- 2-lane 向量循环的「奇余 1 个元素」不再用 hi-only 2-lane 体（lane0 白算一遍再 movhlps 抽高 lane），改为单 lane 标量体：入口守卫已证 kind/len/界内，按原始 IR 顺序发 movsd 装载/标量算术/movsd 写回。判据纯角色/类型（sqrt 需非负证明）。
- 实测：nbody Ir **45.91M → 42.17M（−8.17%）**：j 循环奇尾 89→60 Ir（−29×2/step）、posupd 奇尾 37→20。其余 11 基准逐字节不变。
- **负结论**：posupd 常量 trip=5 展开实测 **+39.0%** Ir（绕过 2-lane 向量化），判负归档；`VECT=0` nbody 193.96M（+322%）、`TAIL_FAST=0` 70.71M（+54%）→ 现状已是局部最优。

## 4. 自举：tools build 9/16 → 10/16

- `dataclasses.asdict` 编译期字段展开（复用 vars() 降级，非反射）；json 动态路径 + `ensure_ascii=`（新 RtFn、`str_new_ascii` 快路径）；unknown 容器上的 `in`（`pa_any_contains` 按运行期种类分派，非容器 CPython TypeError）。
- 实测：tools build 10/16（tu_time_report 可编）；tools check 16/16；stdlib 53/53；suite 793/0、difftest 723/0；3 个新用例 CPython 逐字节。
- **负结论**：asdict「一石二鸟 +2」不成立——`gen_config_registry` 仍有 17 条其它缺口（13 f-string Path/list、2 Path 作值、2 动态 kwargs）；`audit_dict_writes` 真正拦路虎是 dataclass 字段读而非 json。

## 5. 编译速度：编译器自身 `-g` 默认关（`-DPYADAMAS_BUILD_DEBUGINFO=ON` 开启）

- 独立复现 R19 §18.7：`-g` 使 clean build 墙钟 **+38.1%（中位）**、总 CPU +38.7%、C++ TU +44.9%、绑核隔离 +45.4%；链接 +3.65~5.55s；体积 10.0MB→283.5MB（**28.35×**），text/data/bss 两档逐字节相同。
- 落地：`PYADAMAS_BUILD_DEBUGINFO` 默认 OFF（默认配置与基线 226 TU 编译命令 0 差异）；ON→OFF 可逆；显式 Release -g 给 WARNING。默认 Release 仍 `-O2 -DNDEBUG`。
- 本轮同时清理 `build/lead` 历史 cache 里残留的 `-g`（二进制 283.5MB→10.0MB，后续闸门构建更快）。

## 6. 12 基准 Ir（R19 → R20）

| 用例 | R19 | R20 | 变化 |
|---|---|---|---|
| nbody | 45,914,733 | **42,168,912** | **−8.17%**（奇尾标量） |
| 其余 11 例 | — | — | ±0.00% |

## 7. 真实负载（R20）

| 用例 | R19 Ir | R20 Ir | 墙钟 pa/Go |
|---|---|---|---|
| queue_sim | 791.0M | **570.3M（−27.9%）** | **2.13**（原 2.91） |
| sort_struct | 1,071.4M | 1,071.4M | 0.79 |
| rec_memo / obj_dispatch / dict_wordfreq / str_build | — | — | 0.61 / 1.09 / 1.11 / 2.20 |

## 8. 四语言基准（R20 收尾，`--repeat 7`，loadavg 4.8）

| 用例 | PyAdamas | Go | C++ | pa/Go |
|---|---|---|---|---|
| sieve | 5.3 ms | 11.0 | 9.1 | **0.48** |
| nbody | 9.0 ms | 13.0 | 16.2 | **0.69** |
| spectral_norm | 13.1 ms | 15.1 | 23.7 | **0.87** |
| mandelbrot | 12.6 ms | 16.8 | 14.7 | **0.75** |
| matmul | 4.9 ms | 7.8 | 4.4 | 0.63 |
| wordfreq | 15.6 ms | 22.9 | 16.9 | **0.68** |
| collatz | 12.6 ms | 28.3 | 12.5 | **0.45**（Go 该轮异常） |
| fannkuch | 6.0 ms | 12.0 | 6.0 | **0.50** |
| fib | 17.4 ms | 28.3 | 10.4 | **0.61** |
| binary_trees | 4.6 ms | 4.4 | 3.6 | 1.05（噪声） |
| fasta | 4.1 ms | 4.6 | 3.6 | 0.89 |
| nqueens | 90.0 ms | 63.8 | 75.1 | 1.41（该轮噪声；pin-min 77.5） |

## 9. 下一步

1. queue_sim 2.13：simulate 自身仍 383M（index 检查/模 3 常量除）、batch 每元素 ~44 Ir 类型检查可再合。
2. 自举 → 11+/16：gen_config_registry 的 f-string Path/list 13 条、dataclass 字段读、动态 kwargs。
3. nbody：组件轴 SLP（估 −4~5M Ir）或 AVX-512 8-lane 归约；posupd 152 vs C++ 61 Ir/step。
4. thin-lto/PCH 再提速构建（本轮 -g 已省 27%，下一步是链接/头依赖）。
