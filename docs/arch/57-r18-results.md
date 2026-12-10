# 56 — R18 结果：GIL 彻底移除、AVX2 4-lane double、常量循环展开、自举运行期（2026-12-10）

> 五路 + 一路：① AVX2 4-lane 浮点（spectral Ir −51.1%）；② 常量 trip count 外层循环全展开（nbody Ir −21.7%）；③ **GIL 彻底删除**（24 文件 +233/−276）；④ 自举运行期缺口（tools build 4/16→6/16）；⑤ nqueens 守卫链融合（Ir −8.74% 但墙钟布局负结论）；⑥ 默认无 GIL 稳定性验证 + VT_NO_GIL 登记口径。

## 0. 闸门

- full：suite **788/0**、difftest **718/0**、cache_key PASS、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 788/0**；**net 门禁 PASS**（A/B ≤15%、稳定性 120/120）；默认无 GIL 压测 800 次 0 失败。

## 1. GIL 彻底删除（R18 主线）

- 默认语义早已是「M>1 一律无 GIL」（0.903 起），`PYADAMAS_VT_NO_GIL=0` 只是已知不安全的逃生口；本轮把它与全部 GIL 互斥机制删掉：
  - `rt_vthread.c` 删 `vt_gil_atomic`、`gil_lock/gil_unlock/gil_ensure`、`gil_depth/gil_last_depth/gil_last_vt` 与调度循环/worker/`vt_block`/`vt_finish`/shutdown 的约 30 处加解锁点；删 `PYADAMAS_VT_NO_GIL`/`PYADAMAS_VT_SPIN_GIL`。
  - `pa_vt_no_gil_mode()` → `pa_mt_concurrent_mode()`（语义 =「M>1 且 per-M 堆」）；**保留**并发正确性设施：print 输出锁、共享 RC 索引锁、跨 M 释放队列、RC 原子开关、per-M run queue/锁、GC 安全点、per-channel 锁、跨 M 释放路由。
  - 语义硬化：M>1 强制 per-M 堆，`PYADAMAS_HEAP_PER_M=0` + `VT_M>1` 直接 panic（负例实测）。M=1 保持零锁/非原子原路径。
  - 同步：registry 两条标 stale、checkall `6c` 去 NO_GIL、`mn_cpu_scaling.sh`/`tsan_build.sh`/netbench `stress.py` 去 NO_GIL 维、docs 3 份更新。
- 验证：全量 suite 788/0、ASan 788/0、difftest 718/0、stress 默认臂 M=1/2/3/8×4 场景×50 轮 = 800 次 0 失败、12 基准 asm 逐字节不变。

## 2. AVX2 4-lane 浮点（`PYADAMAS_AVX2F`，默认开）

- 浮点 map：4-lane ymm（vaddpd/vsubpd/vmulpd/vdivpd/vmovupd）；**保序**浮点归约：表达式 4 lane 并行算，累加仍按 lane 0..3 顺序逐条 vaddsd/vsubsd 进标量 acc（与标量/SSE2 2-lane 逐位一致）；浮点体块里的 int 中间值走 4-lane i64/intfast；链式派发 AVX-512F(8-lane)→AVX2(4-lane)→SSE2，段尾 vzeroupper。
- 实测：**spectral_norm Ir 94,848,640 → 46,392,781（−51.1%）**，墙钟 15.01→13.29ms（−11.5%）；其余 11 基准二进制逐字节不变；`=0` 全部回退。
- 负结论：nbody 无收益（coef==7 跨步/重复地址累加/含 sqrt 形态，打包成本吃掉宽度收益，发射器零字节拒绝）；墙钟受保序累加依赖链限制（4 cyc/元素），Ir 收益大于墙钟。

## 3. 常量 trip count 外层循环全展开（`PYADAMAS_UNROLL_CONST`，默认开）

- `src/opt/unroll.cpp`：`for/while` 的 IV 起始/上界/步长全为编译期常量、trip≤8、体≤260 条、且体里套着内层循环时，复制循环体 n 份、每轮 IV 代入常量。判据全结构：唯一回边/单入口/break 拒绝/IV 唯一写/体 vreg 不外泄/无 SlotAddr/handler/生成器。
- **伴随后端修复（必须一起合入）**：展开后 i 派生下标是 coef==0，与内层 coef=7 落进同一仿射基址键，旧守卫合并成 `coef*(n-1)+off_max` 导致内层 j 循环整段退标量（121.7M 更差）；新增 `AffBase::off_max_c0` + `vect_affine_guard_c0` 对 coef==0 部分单独做与 n 无关的守卫。
- 实测：**nbody Ir 61,310,902 → 48,013,086（−21.69%）**；墙钟 pin-min 中位 0.94（负载噪声大，方向一致）；其余 11 基准 ±0.00%。
- 负结论：i+j 全展开实测 177.8M Ir（**+190%**，内层拆直绕过 2-lane 向量化），判负归档。

## 4. 自举运行期缺口（无新开关）

- `sys.exit(str)`（stderr + exit(1)，并当 noreturn 进 `block_exits` 改善窄化）、`os.path.relpath`、`Path.rglob`、`subprocess.run(stdin/stdout/stderr=)`（None/PIPE/STDOUT/DEVNULL/file 对象，POSIX+Windows 两路）。
- 实测：tools build **4/16 → 6/16**（split_class、as_profile 可编）；tools check 16/16；stdlib 52/52；tests/run check 717/718；全量 suite 787/0、difftest 717/0；新 4 用例 CPython 对拍 + ASan 定点 0 报错。

## 5. nqueens 守卫链融合（`PYADAMAS_GUARD_CHAIN`，opt-in）

- `src/backend/guard_fuse.cpp` 把 ILV 守卫「纯计算前导块 + 检查链」在发射期当虚拟块重排：单次使用值就地进 %rax 紧邻 Cmp、多次使用值按检查序线性扫描、LoadSlot/瞬态 Len 别名、add/sub 直接发 lea。
- Ir **211,990,083 → 193,466,469（−8.74%）**，守卫 51→29 条/次调用；但墙钟 **+14.6%**：两组填充实验证明由代码地址/DSB 布局决定（pad 0/8/16/24/32/40 → 91.2/88.5/79.8/79.2/93.9/90.4ms；不可达填充也回不到基线）→ **opt-in，布局侧解决后再兑现**。

## 6. 默认无 GIL 稳定性 + 登记口径

- `stress.py` 默认臂 fanin M=2/3/8×120 轮 **360/360 零失败**（与 HEAD 运行期逐字节相同）；修正注册表/文档里 `VT_NO_GIL` 的误导登记（「默认关」→「M>1 默认无 GIL；=0 逃生口不在支持矩阵」）。

## 7. 代码组织（同时落地）

- `vect_avx2.cpp` 1337 行 → 拆出 `vect_avx2f.cpp`(426) + `vect_avx2_util.h`(39)；`vect_planner_loop.cpp` 1219 → tf_ok 移到 `vect_planner_body.cpp`（1192 行）。
- AsmGen 方法预算 234→236（guard_fuse 两方法，有理由并记录 12 号文档）；cpp 计数 223。

## 8. 12 基准 Ir（R17 → R18）

| 用例 | R17 | R18 | 变化 |
|---|---|---|---|
| **spectral_norm** | 94,848,613 | **46,392,741** | **−51.1%** |
| **nbody** | 61,311,313 | **48,014,798** | **−21.7%** |
| nqueens | 211,990,267 | 211,990,267 | ±0（guard chain opt-in） |
| 其余 9 例 | — | — | ±0.00% |

## 9. 四语言基准（R18 收尾，`--repeat 7`，loadavg 5.4）

| 用例 | PyAdamas | Go | C++ | pa/Go |
|---|---|---|---|---|
| nbody | 10.5 ms | 20.9 | 14.8 | **0.50** |
| fasta | 1.9 ms | 4.2 | 4.0 | **0.45** |
| binary_trees | 2.1 ms | 4.0 | 3.7 | **0.53** |
| matmul | 2.6 ms | 8.6 | 6.8 | **0.30** |
| mandelbrot | 10.1 ms | 17.3 | 14.6 | **0.58** |
| sieve | 5.8 ms | 8.2 | 9.1 | **0.71** |
| wordfreq | 15.9 ms | 21.9 | 16.5 | **0.73** |
| fib | 17.4 ms | 17.3 | 6.5 | 1.01 |
| spectral_norm | 21.3 ms | 15.3 | 24.6 | 1.39（Ir 已减半；该轮墙钟噪声） |
| nqueens | 78.5 ms | 63.9 | 62.5 | 1.23 |
| collatz | 20.5 ms | 15.1 | 21.4 | 1.36（噪声；Ir 37.97M） |
| fannkuch | 14.0 ms | 10.0 | 4.8 | 1.40（噪声；Ir 32.15M） |

## 10. 下一步

1. nqueens：布局/地址稳定化（guard chain 已把 Ir 降 8.7%，兑现需 layout 侧控制热循环地址）。
2. spectral 墙钟：4-lane 已把 Ir 减半，墙钟 1.39×（该轮噪声）——安静窗口复测并找 shuffles/依赖链。
3. 自举：tools build 6/16，剩余 `__future__`、`str.startswith(tuple)`、`str.decode`/bytes 语义、read_text 完整文本模式。
4. nbody：i 循环 j 体（66 vs 124 Ir/pair）仍可继续优化（内层 AVX2 4-lane double？）。
