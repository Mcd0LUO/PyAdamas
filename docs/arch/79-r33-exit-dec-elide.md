# 79 — R33/bt13：退出全局根释放改道 RcDecExit（修 R27 遗留）：binary_trees Ir −17.4%、墙钟 −8.3%

> 目标：binary_trees pin 1.13 → <1.05（R32 遗留：启动已优化后仍 1.13）。
> 做法：把 R27 因 obj_dispatch 热循环退化而回滚的 `PYADAMAS_EXIT_DEC_ELIDE` 修好并重新默认开。
> 结论：binary_trees callgrind Ir **4,011,096 → 3,312,321（−17.42%）**、墙钟 A/B **≈0.917（−8.3%）**；
> obj_dispatch Ir 恢复到基线（+33 Ir，R27 缺陷态是 +141.7%）；其余 11 基准 + 4 个 realistic 例 Ir 全在 ±50 内。

## 0. 口径

- 机器：48 核容器（loadavg 5.4–13.5，多子代理并行），A/B 交替、min-of-N（N=31–41）。
- 编译器：基线 `build/lead/pyadamas`（cb580ee8）；本轮私有构建目录
  `/src/luo-proj/.wt/p41-bt13/build/bt13`（**未碰 `build/lead`**）。
- Ir：`valgrind --tool=callgrind`（确定性指标）。
- 墙钟：进程内绑核口径 —— 父进程 `sched_setaffinity` 到按 `/proc/stat` 选出的最闲核、
  每次测量前烧 300ms 拉频、每轮 ABBA 换序、wall/cpu>1.15 的样本丢弃重测、取 min。
  该口径刻意**不带 `taskset` 包装**：本机（容器 overlay/高 load）下 `taskset -c` 每趟
  多 ~0.6–1.4ms 双重 exec 开销且方差大，会把 binary_trees（≈1.4ms 级）的比值糊平。
  官方 pinbench（`bench/compare/run_compare.py --pin`，含 taskset）同窗口下 min 比值
  在 1.03–1.10 间翻号，**判读请以安静窗口的 lead 复测为准**；本页给无 wrapper 的同核口径。

## 1. 背景（R27 为什么回滚）

R27 引入 `PYADAMAS_EXIT_DEC_ELIDE`：`lower` 的 `release_globals` 对已定型堆全局改发
`pa_rc_dec_exit`（实例交给紧随其后的 `pa_gc_shutdown` 整链释放，不再逐对象 RC 级联）。
当时默认开后 obj_dispatch 热循环 Ir 1.13G→2.73G，根因未查清 → **默认回滚成 opt-in**。

本轮定位：`src/lower/borrow.cpp` 的借用分析用 `is_global_exit_load` 识别「出口释放装载」，
判据里写死 `RcDec`。改成 `RcDecExit` 后：

1. 出口 `load.global g; rc_dec_exit` 不再被认成「出口释放」，而是当成普通读；
2. `walk_uses` 的 `use_ok` 拒绝这个消费点 → 整个入口私有全局借用候选被拒；
3. 模块级 `for s in shapes:` 的循环变量 `s` 退回「每轮 RcInc/load/StoreGlobal/RcDec」+
   `load.global` 读 self（obj_dispatch 内层循环每轮 +26 条指令），64M 轮 = +1.6G Ir；
4. 同时 `global forwarding`（`opt/forward.cpp` 的 `global_forward_safe` 拒绝跨 RcDec 转发）
   也因此失效 —— R27 猜测的「global forwarding 被关掉」就是这个链条的末端表现。

## 2. 改动（3 个文件）

- `src/lower/borrow.cpp`：`is_global_exit_load` 接受 `RcDec` / `RcDecExit` 两种出口释放形态；
  `use_ok` 的「释放类消费」黑名单补 `RcDecExit`（借用值身上没有可放弃的引用）。
  两种形态在借用改写里处理一致：`[load; dec]` → `[const 0; store.global g, 0]`。
- `src/lower/impl_slots.cpp`：`exit_dec_elide_on()` 默认翻转成开（`PYADAMAS_EXIT_DEC_ELIDE=0` 回退，
  **逐字节**）。语义安全性沿用 R27 的设计：类实例一定在 GC 堆链上；有 `__del__` 的类由运行期
  `pa_has_del_classes` 退回 `pa_rc_dec`，退出时序不变；str/list/dict 等仍走 `pa_rc_dec`。
- `tools/config_registry.def`：登记表默认值 `off → on`（缓存键 `src/driver/build_cache.cpp` 早已包含该名字）。

## 3. 实测

### 3.1 callgrind Ir（-O2，基线 vs 本轮默认）

| 用例 | 基线 | 本轮 | 变化 |
|---|---|---|---|
| **binary_trees** | 4,011,096 | **3,312,321** | **−17.42%** |
| obj_dispatch | 1,129,334,336 | 1,129,334,369 | +33（恢复基线；缺陷态 +141.7%） |
| sieve | 2,248,465 | 2,248,484 | +19 |
| wordfreq | 76,122,263 | 76,122,284 | +21 |
| spectral_norm | 46,317,356 | 46,317,405 | +49 |
| fannkuch | 24,621,485 | 24,621,485 | ±0 |
| queue_sim | 328,022,524 | 328,022,538 | +14 |
| dict_wordfreq | 947,610,356 | 947,610,398 | +42 |
| sort_struct | 993,522,464 | 993,522,477 | +13 |
| rec_memo | 1,782,753,265 | 1,782,753,264 | −1 |

binary_trees 释放侧从「逐对象 RC 级联」换成「整链释放」： `pa_rc_dec_slow'2` 438,058、
`rc_unlink` 323,592、`rc_page_del` 240,177、`pa_rc_dtor_instance'2` 73,692、`pa_rc_dec_slow` 123,169、
`rc_index_del_ctx` 36,864 等（合计 ≈1.5M Ir）消失，换 `pa_gc_shutdown` 241,936 + `gc_phase_dec`
139,196 + `pa_rc_release_instance` 73,710 + `pa_gc_unref_child` 61,418（合计 ≈0.56M）。
其余 11 个基准与 4 个 realistic 例的 asm 只有「每堆全局一次调用从内联 dec 序列换成 RcDecExit」，
代码反而短几十字节（例：spectral_norm 45,795→45,734 条），Ir ±50 内。

### 3.2 binary_trees 墙钟（进程内同核 pin-min，min-of-N）

| 轮次窗口 | pa 基线 | pa 本轮 | Go | new/base | pa/Go 基线→本轮 |
|---|---|---|---|---|---|
| load 5.4，41 轮 | 1.5041 ms | 1.3774 ms | 1.3662 ms | **0.9156** | 1.101 → **1.008** |
| load 13.5，41 轮 | 1.4855 ms | 1.3661 ms | 1.3287 ms | **0.9196** | 1.118 → **1.028** |
| load 9.1，31 轮 | 1.5181 ms | 1.3888 ms | — | **0.9149** | — |

三个独立窗口一致 **−8.3%±0.5%**。按 R32 表基线 pa/Go = 1.13 外推 → **≈1.035**（<1.05）。
CPU 时间（rusage）同向：1.291→1.173 ms（−9.1%，load 13.5 窗口），说明收益不是调度假象。

### 3.3 回退与其它

- `PYADAMAS_EXIT_DEC_ELIDE=0`：12 个 classic 基准产物与基线 `build/lead` 构建**逐字节相同**（12/12）。
- 12 基准 × -O0..-O3 输出与 CPython 逐字节一致（48/48）。

## 4. 闸门

- 全量 suite（私有构建）**806/0**；difftest **736/0**；bench-12x4（-O0..-O3 × 12 输出）**48/48**。
- ctest（私有构建）：14 项中 13 通过；`pyadamas_pkg` 失败（23 处 segfault）——
  **用基线编译器 `build/lead/pyadamas` 在同一 worktree 复现同样 23 处**，与本次改动无关
  （本 worktree/环境预存问题，建议 lead 在 `build/lead` 主构建下复核）。
- 定向 ASan（`--asan -O2`，`ASAN_OPTIONS=detect_leaks=1`）：binary_trees / obj_dispatch /
  del_method / rc_ctor_gc_root / 195_global_release_order / 09_class / 497_class_semantics **7/7 干净**。
  本项不改 runtime（`pa_rc_dec_exit` 等是 R27 既有实现），按 AGENTS §3 不跑全量 ASan。

## 5. 风险 / 未验证

- 默认翻转会让所有产物 build-id 变化 → modcache/progcache 一次性全 miss（与历次默认翻转同）。
  `=0` 提供逐字节回退。
- `pa_rc_dec_exit` 在 per-M 堆模式（`VT_M>1`）下同样跳过实例级联；该路径由 R27 默认开期间的
  闸门与本轮 suite（含 mn/vthread 用例）覆盖，但本轮未单独做 M>1 的压力/ASan 复核。
- `__del__` 类保留逐对象路径（运行期判 `pa_has_del_classes`）；`del_method` 定向 ASan 口径输出不变。
- 12 基准墙钟本轮只做了 Ir 判据 + 噪声窗口 A/B（load 11–17），**无回归**以 Ir 为准；
  安静窗口的 pin-min 12 基准表请 lead 收口。
- 未继续压启动（binary_trees 墙钟仍有 ≈50% 在进程启动）：试验性 `-static` 手链单测可再省
  ≈0.11ms（−7.5%）启动，但 cffi/dlopen、NSS、ASan 运行时兼容面未验证，本轮不纳入。

## 6. 负结论 / 复现

- 负结论：R27 把「obj_dispatch 退化」归因于 global forwarding 本身并不可修 —— 真正修法是让
  借用分析认识新的出口释放形态；仅补 `global_forward_safe` 白名单不能救（候选在更早的
  `walk_uses` 就被拒）。
- 复现：

```bash
# 构建（私有构建；不碰 build/lead）
cmake -S . -B build/bt13 -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/bt13 -j16
build/bt13/pyadamas build -O2 --rebuild bench/compare/binary_trees.py -o /tmp/bt
# Ir
valgrind --tool=callgrind --callgrind-out-file=/tmp/cg.out /tmp/bt
# 回退逐字节核对（=0 产物 vs 基线编译器产物；12 个 classic 基准实测全同）
PYADAMAS_EXIT_DEC_ELIDE=0 build/bt13/pyadamas build -O2 --rebuild bench/compare/binary_trees.py -o /tmp/bt_off
/src/luo-proj/pyadamas/build/lead/pyadamas build -O2 --rebuild bench/compare/binary_trees.py -o /tmp/bt_base
cmp /tmp/bt_off /tmp/bt_base
```

## 7. 文件

- `src/lower/borrow.cpp`（+20/−4）：出口释放形态识别 + 消费黑名单。
- `src/lower/impl_slots.cpp`（注释改写 + 默认值翻转）。
- `tools/config_registry.def`（`PYADAMAS_EXIT_DEC_ELIDE` 默认 on）。
- 本文档；`docs/experiment-switches.md` 补登记行。
