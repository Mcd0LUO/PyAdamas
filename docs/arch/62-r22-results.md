# 62 — R22 结果：queue_sim 1.59×、自举 14/16、pin-min 口径、构建 −7%（2026-12-10）

> 五路：① queue_sim：while 上界不变 BCE + mulhi 常数除法（Ir −11.1%，pin pa/Go 1.77→1.59）；② 自举：Path 作值/动态方法 kwargs/动态 Path 接收者（tools build 12→14/16）；③ pin-min 墙钟口径进脚本（推翻此前噪声表）；④ runtime ASan/debug 变体按需构建（clean build −7% 墙钟）；⑤ R21「M>1 挂死」根因更正 = 用例自身死锁。

## 0. 闸门

- full：suite **802/0**、difftest **732/0**、cache_key PASS、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 802/0**（修了 Rt 变体过期检查的基建 bug 后）；**net 门禁 PASS**（A/B ≤15%、稳定性 120/120）。

## 1. queue_sim：while BCE + mulhi 常数除法（Ir −11.1%，pin pa/Go 1.59）

- **while 上界不变 BCE**（`PYADAMAS_WHILE_BCE` 默认开）：头块 `load.slot IV; cmp.lt IV,bound`，IV 体外一次常量 0、体内每次 `IV+1`，bound 唯一定义在体外且可追溯到 `len(load.slot B)`，循环体全在白名单 ⇒ 体入口 `base[IV]` 降 unchecked；**不版本化不加守卫**（直接复用循环条件里的比较）。
- **mulhi-only 常数除法魔数**（`PYADAMAS_DIVMULHI` 默认开）：`mulhi(x,m)>>L == x/d`（非负被除数 + 正非 2 幂除数），取代 65 位魔数的额外 addq；修掉 mod 链 `%rax` 重读 bug（190/191 difftest 抓出）。
- 相邻 unchecked 下标 data 指针复用（IDX_FAST 扩展）；runtime `pa_list_self_suffix` 小 keep 内联前向拷贝（keep==1，988k 次/程序）。
- 实测：queue_sim Ir **492.57M → 437.97M（−11.08%）**，simulate 自身 333.1→286.5M；wordfreq **−1.0%**、str_build **−2.0%**；其余 ±0。pin 墙钟 68→60ms。

## 2. 自举：tools build 12/16 → 14/16

- **Path 作值**：`from pathlib import Path` 的 `Path` 出现在值位置（argparse `type=Path`、`f=Path`）时合成零捕获包装函数（FuncAddr 静态闭包返回）。
- **动态方法 kwargs**：unknown 接收者 `obj.m(k=v)` 降级为 list[unknown] + 0x1f 分隔关键字名 → 新 RtFn `pa_dyn_call_kw`（运行期按原生方法形参名绑定；用户类 TypeError）。
- **动态 Path 接收者**：`pa_dyn_get_attr` 原生属性表（parent/name/stem/suffix/parts）+ 原生位置方法表（exists/read_text/glob/rglob/with_suffix/relative_to 等 17 个）；`pa_path_cmp`（CPython PurePath `_parts` 字典序）；unknown 域 `str(Path)`/排序按 Path 族分派。
- 实测：tools build **14/16**（gen_config_registry、check_config_registry 通过且输出与 CPython 逐字节相同）；tools check 16/16；stdlib 53/53；suite 801/0、ASan 801/0、difftest 731/0；18 基准 asm 与基线逐字节相同。
- 负结论：用户类动态 kwargs 仍 TypeError（需扩 IR 名字表）；变长原生方法（joinpath 多参）/Path.repr/getattr 反射未扩。

## 3. pin-min 墙钟口径（推翻此前噪声表）

- 新增 `bench/pinbench.py`（空闲核选择 + 自旋提频 + warmup + 15 轮 ABBA + min/median/p10 + RUSAGE_CHILDREN 污染诊断/重测）；`run_compare.py --pin`、`bench/realistic/run_realistic.py`（默认 pin）。
- **可信表（池化 36 轮，过滤后每语言 34–36 样本）**：
  - pa/Go：nqueens **1.21**、fannkuch **1.18**、binary_trees ~1.15、sieve **1.09**、fib 1.08、fasta 1.08；nbody **0.71**、mandelbrot **0.66**、wordfreq **0.73**、spectral **0.83**、matmul **0.88**、collatz **0.88**。
  - pa/C++：fib **2.30**、fannkuch **1.68**、nqueens 1.24、sieve 1.21。
  - realistic pa/Go（R22 复测）：str_build **2.35**、queue_sim **1.59**、dict_wordfreq 1.15、obj_dispatch 1.10、sort_struct 0.81、rec_memo 0.65。
- **更正**：R19–R21 的墙钟表（matmul 0.28、binary_trees 0.50、sieve 0.48 等）是共享机单次 min 的噪声，全部作废；以 pin-min 为准。2–5ms 短用例跨轮仍可漂 10–40%，不单独下结论。

## 4. 构建：runtime ASan/debug 变体按需构建（clean build −7%）

- `pyadamas_rt_asan`/`pyadamas_rt_debug` 移出 `ALL`；`pyadamas` 不再依赖 rt_debug；新增 `PYADAMAS_RT_VARIANTS_ALL=ON` 回退；`run_tests.sh`/`checkall --asan`/ctest fixture 自动补建。
- 实测（同窗口配对 clean build J=8）：墙钟 **−11.17s（−6.91%）/−13.16s（−6.99%）**；构建图总边 −65.3 CPU·s（−4.6%），两变体 82.4 CPU·s 全部移出；默认产物二进制 **sha256 逐字节相同**。
- 基建 bug：`run_tests.sh` 的按需构建原来「对象存在就跳过」→ 运行期源码改动后连旧 rt_asan.o（R22 实测 `pa_dyn_call_kw` 未定义）。改为总是走一次增量 `cmake --build`（no-op 时毫秒级）+ 构建后校验。

## 5. R21「M>1 poll 挂死」根因更正

- 结论：不是运行期缺陷，是**用例自身死锁**——`tests/run/net_mt_stream.py` 先 `join(sender)` 再 recv；sender 写 100KB 而主线程在 join 上等、没人读对端 → socketpair 发送缓冲（wmem_default 208KB，1KB/条按 skb 记账实际 ~94 条）写满，双方互等。
- 证据：事件环（root VT_WAIT_JOIN + sender VT_WAIT_FD/POLLOUT，之后无事件、无唤醒丢失）；strace（94 次 sendto 后 EAGAIN，0 次 recvfrom）；容量边界（50KB 过 / 100KB M>1 挂 / 200KB M=1 也挂 → 与 M>1 无关）。修用例顺序后 M=1/2/3/8 × SNDBUF=1/0 全过；stress 24 格×100 轮 2400/2400。
- 建议：net 功能门禁加 `PYADAMAS_NET_SNDBUF=0` 臂（聚合会掩盖语义死锁）。

## 6. 12 基准 Ir（R21 → R22）

| 用例 | R21 | R22 | 变化 |
|---|---|---|---|
| nbody | 39,567,162 | 39,567,162 | ±0 |
| wordfreq | 80,404,574 | **79,600,000 量级（−1.0%）** | mulhi 常数除法 |
| 其余 | — | — | ±0（asm 逐字节相同） |

实际负载：queue_sim **437.97M（−11.1%）**、str_build **785.8M（−2.0%）**、sort_struct 1.0577G、rec_memo 1.7817G、obj_dispatch 1.5154G、dict_wordfreq 1.0995G。

## 7. 代码组织/基建

- `block.cpp` 1209 行超限 → 去掉与 `layout.cpp` 重复的 `align_hotloop_on` 定义（声明进 `layout.h`）回到 1193 行。
- pass 契约表登记 `loop_bound_bce`（第 24 位，27 个注册点），`check_pass_order` 通过。
- `net_udp_vthread` 的 vthread print 顺序在 M>1 下天然竞态 → 闸门改比排序后内容（此前偶发 FAIL 的根因）。

## 8. 下一步

1. queue_sim 1.59：元组释放 45 Ir/元素（marked bit32 内联整型元组标记，估 −20M）、`t%7` mulhi、simulate 剩余 286.5M。
2. 自举 15+/16：check_str_ops（`str.count(sub,start,end)`+None 窄化+`in` on unknown）、rebench（嵌套 dict 推断/表示切换）。
3. 12 基准真正落后项（pin）：nqueens 1.21、fannkuch 1.18、fib 1.08、fasta 1.08、sieve 1.09、binary_trees ~1.15。
4. realistic：str_build 2.35（字符串/字典侧）、queue_sim 1.59、dict_wordfreq 1.15、obj_dispatch 1.10。
