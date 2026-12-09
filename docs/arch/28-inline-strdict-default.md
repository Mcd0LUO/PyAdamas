# 28 — R4 默认化评估：`PYADAMAS_INLINE_STRDICT` 默认开的收益与风险（2026-12-09）

> 结论先行：**语义安全，但当前实现不是「命中即纯赢」**。开关把**所有** dict 取/写/存在性调用
> 换成 `_str` 入口，由运行期守卫决定走快路径还是回落 —— 所以 `dict[str, 标量]` 热点大赢，
> **非 str 键 / 未注解 `{}` / 堆值域 dict 的热点要付回落税**：
> - `bench/realistic/dict_wordfreq`(dict[str,int]) Ir **−16.0%**、墙钟 **−12.0%**；`bench/compare/wordfreq` Ir **−8.9%**；跨模块真实风格小程序 Ir −7.8%。
> - `bench/realistic/rec_memo`(dict[int,int]) Ir **+8.4%**、墙钟 **+8.1%**；`tests/run/205_dict_scalar_destroy`(未注解 `{}`) Ir +5.0%；`bench/daily` 的 d4_primes +2.3%、d6_rec_memo +2.2%。
> - 语料净：`bench/daily` 23 例 Ir **−0.04%**、墙钟 −0.3%；`bench/realistic` 6 例 Ir −0.72%、墙钟 −0.7%（dwf 的赢与 rec_memo 的输几乎抵消）。
>
> **建议：本版保持 opt-in，先做 P8-R4b 两项收口（§7.4）再默认开**：① 调用点只在静态 key=str 且值域=标量时换符号（消除 int/未注解 dict 税）；② 回落路径尾调用化（`pa_dict_set_str` 回落实测 **25 Ir/次**，get/try_get 4–8 Ir/次）。收口后预期 str 形状收益全额保留、rec_memo 类税归零，届时满足「命中即纯赢」再默认开。
>
> 全闸门 flag-on（`build/lead/pyadamas`，0d003c8a）：suite **759/0**、difftest **690/0**、cache_key 全绿、bench-12x4 48/48 逐字节一致；语义/失败路径/ASan 全部一致（§5/§6）。

## 0. 判据

`docs/experiment-switches.md` §2 的默认化判据（P6 的 BORROW_OPT/STR_IADD 都按它保持 opt-in）：

1. **语义安全**：全闸门绿、失败路径与 flag-off 逐字节一致；
2. **命中即纯赢**：flag-on 不得让任何「未命中形状」变慢（未命中应近似零成本）；
3. **语料收益**：日常/真实语料要有越过噪声带的净收益，而不只是单点基准。

R4 当前实现满足 1；**不满足 2**（int/未注解 dict 形状 +8.4% Ir）；**不满足 3**（daily 语料 −0.04%）。
因此 `docs/experiment-switches.md` 的「保持 opt-in（R4 第一版）」维持不变，默认化推迟到 R4b。

## 1. 环境与口径

| 项 | 值 |
|---|---|
| 编译器 | 主树预编译 `build/lead/pyadamas`（0.952，基线 0d003c8a，P6 已合入；本评估未构建编译器） |
| 机器 | Xeon Gold 6252 @ 2.10GHz；cpuset 24-47,72-95（48 可用核） |
| 多租户负载 | 测量期间 1min loadavg 5–24 波动；墙钟用 flagbench 交替 A/B 抗噪，Ir 不受负载影响 |
| perf | `perf_event_paranoid=4`、无 CAP_PERFMON → `instructions:u` 不可用；checkall 的 perf/avx512/vect 三闸门 SKIP |
| Ir | `valgrind --tool=callgrind`（同二进制重复跑 Ir 逐条确定） |
| 墙钟 | `tools/flagbench.sh`：同编译器、两侧独立 `PYADAMAS_CACHE_DIR` + `--rebuild`、打乱顺序、奇偶轮交换、BURST 连跑、中位/p25（daily: 15 轮×BURST20；realistic: 9 轮×BURST5） |
| flag-off/on 产物 | 同源码、同编译器，仅切 `PYADAMAS_INLINE_STRDICT`；两侧输出逐字节比对（全 SAME） |

基线自检：wordfreq flag-off 实测 **221,890,636 Ir**，与 `docs/arch/27-p6-results.md` 的 221.89M 一致；
flag-on 实测 **202,196,492 Ir**，与 27 文档的 202.20M（−8.9%）一致。

## 2. 开关实现与 flag-off 不变性

- 换符号（`src/backend/call_inst.cpp`）：DictGet/DictSet/DictContains/DictTryGet/GetOr/GetOpt/Bump
  → `pa_dict_*_str` / `pa_dict_bump_str`；实参编组不动。
- 运行期守卫（`runtime/rt_dict.c`）：`key_kind==1 && hash_slot<0 && eq_slot<0`；set 另要求
  `key_own==1 && val_own==0 && pa_gc_incr_mark_fast==0`；bump 无增量标记守卫。不满足 → 回落原入口。
- **flag-off 时调用符号与实参编组逐字不变**：无 dict 用例（nbody、str_build）`asm` 逐字节相同（diff 0 行）；
  `inline_dict_smoke.py` 的 asm 差异 348 行全是 dict 调用目标/函数族（14 contains/31 get/38 set/… → `_str` 同名族）。
- 产物体积：有 dict 调用的程序 **+4.2 KB**（链接期 gc-sections 拉入 `_str` 函数族）；无 dict 调用 0 字节。编译时间两侧同量级（--rebuild 单模块 0.14–0.19 s）。

## 3. 指令数（callgrind Ir，同 N）

主表（Ir = PROGRAM TOTALS；Δ = on 相对 off）：

| 用例 | 形状 | off Ir | on Ir | Δ |
|---|---|---:|---:|---:|
| `bench/compare/wordfreq.py` | dict[str,int] 热 | 221,890,636 | 202,196,492 | **−8.87%** |
| `bench/realistic/dict_wordfreq.py` | dict[str,int] 热 | 1,441,589,267 | 1,210,544,394 | **−16.03%** |
| 跨模块小程序（词频 + 排序，2 模块） | dict[str,int]/set[str] 跨模块 | 57,375,098 | 52,918,231 | **−7.77%** |
| `bench/daily/b4_wordfreq.py` | Counter(str) | 82,632,242 | 81,922,742 | −0.86% |
| `bench/realistic/rec_memo.py` | **dict[int,int] 热** | 1,816,378,040 | 1,969,257,959 | **+8.42%** |
| `tests/run/205_dict_scalar_destroy.py` | **未注解 `{}` 热** | 353,496,967 | 371,054,736 | **+4.97%** |
| `tests/run/inline_dict_smoke.py` | 混合形状（小） | 1,214,279 | 1,220,391 | +0.50% |
| `tests/run/14_dict.py` | 混合（小） | 425,534 | 425,766 | +0.05% |
| `tests/run/231_float_dict.py` | dict[str,float]（小） | 778,775 | 782,099 | +0.43% |
| `tests/run/260_dict_hole_fill.py` | 混合（小） | 429,686 | 429,503 | −0.04% |
| `bench/realistic/obj_dispatch.py` | 无 dict | 3,180,649,578 | 3,180,649,569 | ≈0（asm 相同） |
| `bench/realistic/queue_sim.py` | 无 dict | 1,574,245,345 | 1,574,245,746 | ≈0 |
| `bench/realistic/str_build.py` | 无 dict | 1,116,294,662 | 1,116,294,651 | ≈0（asm 相同） |

语料聚合（同机同窗，逐用例 Ir 相加）：

| 语料 | 用例数 | off Ir | on Ir | Δ |
|---|---:|---:|---:|---:|
| `bench/daily/*.py` | 23 | 614,328,703 | 614,103,072 | **−0.04%** |
| `bench/realistic/*.py` | 6 | 10,808,447,627 | 10,730,283,059 | **−0.72%** |

### 3.1 机制分解

wordfreq（win）：`pa_str_eq` 17.25M + `dict_lookup` 12.79M 被吃进直线探测（不再分派三层）；
`pa_dict_set` 28.93M → `pa_dict_set_str` 25.55M；`pa_dict_try_get` 7.99M → `pa_dict_try_get_str` 21.56M（原来外置的探测/比较成本被重新计入入口）；`dict_str_hash` 10.47M 不变（chash 缓存本就在基线里）。净 −19.69M。

rec_memo（税）：dict[int,int] 的每次调用都走 `_str` 包装再回落 —— `pa_dict_set_str` **117.0M**（25.0 Ir/次 × 4.68M 次）
+ `pa_dict_try_get_str` **35.9M**（4.0 Ir/次 × 8.97M 次）= +152.9M。通用入口自身的成本不变（`pa_dict_set`/`pa_dict_try_get`/`dict_lookup` 两侧逐条相同）。
25 Ir 的来源（`objdump`）：`pa_dict_set_str` 的 prologue（push 5 个 callee-saved + stack canary + 0x50 栈）在**守卫之前**，
回落时只能先还原再 `jmp pa_dict_set`（不是干净的尾调用）；而 get/try_get/contains 的守卫在 prologue 前，回落就是一条 `jmp`（4–8 Ir）。

## 4. 墙钟与内存

flagbench（`PYADAMAS_INLINE_STRDICT` 翻转；中位 / p25）：

| 用例 | off | on | Δ | p25Δ |
|---|---:|---:|---:|---:|
| dict_wordfreq | 246.12 ms | 216.65 ms | **−12.0%** | −11.8% |
| rec_memo | 243.64 ms | 263.44 ms | **+8.1%** | +8.0% |
| obj_dispatch | 323.66 ms | 322.30 ms | −0.4% | −0.1% |
| queue_sim | 212.21 ms | 212.19 ms | −0.0% | −0.2% |
| sort_struct | 369.60 ms | 370.47 ms | +0.2% | +0.1% |
| str_build | 140.76 ms | 140.46 ms | −0.2% | +0.1% |
| **realistic 合计** | 1536.00 ms | 1525.52 ms | **−0.7%** | — |

`bench/daily` 23 例（15 轮 × BURST20）合计 **234.31 → 233.64 ms（−0.3%）**，单例全部落在 ±1.7% 内
（b4_wordfreq −0.7%、d6_rec_memo +0.9%、d3_integrate +1.7%）；日常用例被进程启动主导，<100ms 用例的墙钟分辨率有限。

峰值 RSS（`/usr/bin/time -v`，Max RSS）：wf 1612/1592 kB、dwf 1608/1592 kB、recmemo 1596/1584 kB、b4wf 4700/4668 kB、
跨模块小程序 1580/1596 kB（off/on）—— **无可见差异**（±1% 内）。产物 +4.2 KB（§2）。

> 墙钟主证据用 flagbench（交替/打乱/BURST/多轮中位，loadavg 5–9）。另做了两组 min-of-7（绑核 + 交替 A/B）：
> 非交替组在 loadavg 19–24 时被抢占污染（b4wf +50.7% 等），不可用；交替组（loadavg ~15）：
> wf −3.4%、dwf **−13.8%**、rec_memo **+9.9%**、b4wf +0.7%、跨模块小程序 +5.4%（Ir 为 −7.8%，短用例墙钟噪声大）。
> 短用例（<30 ms）在多租户负载下墙钟噪声 ±5–10%，只有 dwf/recmemo 的量级与符号稳定可复现；
> 决策以 flagbench + Ir 为准（dwf −12% vs −16% Ir、rec_memo +8.1% vs +8.4% Ir）。

## 5. 全闸门（flag-on，`--no-build`，主树 `build/lead/pyadamas`）

quick（`tools/checkall.sh --no-build --quick`）：

| 闸门 | 结果 | 备注 |
|---|---|---|
| suite | PASS 231 ran ok / 0 失败 | quick.list 子集；quick 模式 modules/fail/strict 全跑 |
| difftest | PASS 163 用例 / 0 不一致 | -O0 vs -O2（两侧都 flag-on） |
| check_size / binary_size | PASS | 产物体积门禁在 +4.2KB 下仍过 |
| win64_target | PASS | asm 8 + COFF 3 + wine 实跑 12，输出一致 |
| avx512_vect | SKIP | 本机 perf 不可用（非回归） |
| mn_skeleton | **FAIL（假红）** | 只有 `net_udp_vthread` M=3 rc=124（20 s timeout）；单跑复验 off 5/5、on 5/5 全过（~20 ms）→ 高负载下的 UDP 超时抖动 |

full（`tools/checkall.sh --no-build --full`，**建议作为权威结果**）：

| 闸门 | 结果 | 备注 |
|---|---|---|
| suite | PASS **759 ran ok / 0 失败** | 全量 |
| difftest | PASS **690 用例 / 0 不一致** | 全量 |
| check_size / binary_size | PASS | |
| win64_target | PASS | flag-on 下 Win64 可用性不回归 |
| avx512_vect / vect-variants / perf-baseline | SKIP | `perf_event_paranoid=4`，环境限制（checkall 自身判定 SKIP，非 FAIL） |
| mn_skeleton | PASS | 与 quick 的一次 UDP 抖动对照，确认是环境假红 |
| cache_key | PASS | 29.32 s；脚本启动会消毒外部 `PYADAMAS_*`（`tests/cache_key_test.sh:78`），flag-on 外部环境不影响判定 |
| bench-12x4 | PASS **48/48 逐字节一致** | 12 基准 × 4 优化档输出与 CPython 一致 |
| git-status | PASS 0 项变更 | |

定向用例：`PYADAMAS_TEST_FILTER='*dict*'` flag-on → 22 个 dict 用例 ran ok、1 个预期拒绝（f08_dict_key）；
`PYADAMAS_TEST_FILTER='inline_dict_smoke.py'` flag-on → ran ok。
**注意**：任务原文的 `PYADAMAS_TEST_FILTER='inline_dict_smoke'` 匹配 0 个用例（filter 按 basename glob 匹配，须带 `.py`）。

## 6. 失败路径与语义钉子（flag-on vs flag-off）

| 探针/用例 | 覆盖 | 结果 |
|---|---|---|
| `bench/daily` 23 例 + `bench/realistic` 6 例、`tests/run` 8 例、跨模块小程序 | 输出逐字节 | 全部 SAME |
| 自写边界探针（长度 0/7/8/9/16/17、同长仅末字节不同、动态等值不同对象、`a\x00b`、UTF-8、4000 次删除重插墓碑 churn、迭代顺序、keys/values/items、set[str]、dict[str,str]） | 快探测/等值判定 | off/on/CPython 三者逐字节一致 |
| `tests/run/278–282_gc_incr_*`（5 例） | 增量标记期（含 `PYADAMAS_GC_INCR_MARK=1` 复跑） | 无标记/标记两模式下 off/on 输出一致 |
| dwf / 跨模块小程序 / 边界探针 with `PYADAMAS_GC_INCR_MARK=1` | 增量标记期 set 回落 | 输出一致（set 回落是设计内的正确性守卫） |
| `tests/run/500_unknown_instance_hash.py`、`497_class_semantics.py`、`121_decorated_dunder.py` | 类 `__hash__`/`__eq__` key（hash_slot/eq_slot ≥ 0 → 回落） | off/on 一致（含增量标记模式） |
| 非 str 键域（int/float/bool/unknown） | 回落 | `inline_dict_smoke` §7 与边界探针均一致 |
| 跨模块 dict 传参（模块 A 建 dict[str,int] → 模块 B 读写/合并/返回 set[str]） | 跨模块形状 | 输出与 CPython 一致，off/on 一致 |
| ASan 抽 3 例（`--asan`：inline_dict_smoke、205_dict_scalar_destroy、跨模块小程序） | UAF/越界 | off/on 均 0 条 AddressSanitizer 错误、输出一致 |
| ASan `detect_leaks=1`（smoke、205） | 泄漏对比 | smoke 两侧 0 泄漏；205 两侧都是同一处 14,400 B 既有泄漏（与 flag 无关，两模式字节数相同） |

## 7. 默认化前置条件与风险

### 7.1 缓存键：默认切换 = 全量缓存一次性失效

- 现状：`toolchain_id()` = exe build-id ⊕ `rt.o` 摘要 ⊕ fmt/abi ⊕ nb/nbi ⊕ cg 串；
  `PYADAMAS_INLINE_STRDICT=<值>` **只有在环境变量被设置时**才进 cg 串（`build_cache.cpp` 的 presence 循环）。
- 默认 flip 必须重建编译器 → build-id 变 → modcache **全部 miss 一次**。本机实测 `build/lead/modcache` 458 条 / 189 MB；
  单模块冷编 ~0.16 s → 全项目（458 条）一次性重编 ≈ 1 分钟级，对套件/基准首跑就是慢一档。这是**预期的一次性代价**：
  旧产物（通用入口）与新默认（快入口）语义等价，不会残留错值命中。
- **但**若 CI/自定义工具链用 `PYADAMAS_TOOLCHAIN_ID` 覆盖身份（`toolchain_id()` 直接 `return env:<id>`，不含 build-id），
  默认切换不会自动失效 → 会命中旧默认关的产物。当前表现是「静默失去优化」而非错值（快/通用入口语义等价），
  但这是缓存身份纪律的漏洞；默认化时应把**有效模式**显式折进键（见 7.2 第 2 条）。

### 7.2 默认化改动清单（lead；本评估分支一处未改）

1. `src/main.cpp`：`prog.inline_strdict = e ? (e != "0") : true;`（默认开、`=0` 逃生口），并更新注释；
2. `src/driver/build_cache.cpp`：把**有效模式**显式折进 `toolchain_id`（如 `|strdict:on`），不再依赖 exe build-id 兜底；
3. `tools/config_registry.def`：`PYADAMAS_INLINE_STRDICT` 默认列 `off` → `on`；
4. `docs/experiment-switches.md`：该行结论从「保持 opt-in」更新；
5. `tests/cache_key_test.sh`：`flip_value` 里 `PYADAMAS_INLINE_STRDICT` 由 `echo 1` 改为 `echo 0`（默认开后翻转侧）；
6. `docs/index.md`：加本文件索引行。

### 7.3 未收口前的风险（按重要性）

1. **int 键 / 未注解 `{}` dict 热点 +5~8%**：回落税 25 Ir/set、4 Ir/get；墙钟 rec_memo +8.1%（已验证可复现）。
2. **dict[str, 堆值] 的 set 也回落**（val_own/key_own 守卫不满足）→ 同 25 Ir 税；如 `dict[str,list]` 的写入密集代码
   （`c2_inventory` 有该形状，仍有别的 str-int dict 收益抵消，净 −1.51%）。
3. **增量标记期**：`PYADAMAS_GC_INCR_MARK=1` 时**所有** set 回落 → set 侧收益归零（get/contains 仍快）。
   当前默认 GC 不是增量标记，影响=0；若将来 GC 默认改增量，会吃掉 set 侧收益（wordfreq 每轮 2 次 dict 调用里 1 次是 set）。
4. **收益集中在 dict[str,标量] 热循环**：日常语料（23 例）净 −0.04% Ir / −0.3% 墙钟，没有越过噪声带。

### 7.4 P8-R4b 收口建议（预计 0.5–1 天，两处独立、可分别验证）

(a) **静态形状收窄**：lowering/IR 把「dict 静态 key 类型=str 且值域=标量」位带到 `call_inst`，只有满足时换 `_str` 符号；
    未注解 `{}`、非 str 键、堆值域 dict 保持通用符号。→ int/未注解税归零（rec_memo 回 1.816B、205 回 353M），
    需新增 IR op 位或 RtFn 变体（改动面：IR 结构 + lower + backend）。
(b) **回落路径尾调用化**：守卫移到 prologue 之前（不 push callee-saved、不建 canary），slow path 拆独立 noinline 函数。
    → set 回落 25 → ~4 Ir，get/try_get/contains 4–8 → ~2 Ir。改动面仅 `runtime/rt_dict.c`。

预期验收：wf −8.9% / dwf −16.0% 保留、rec_memo Δ≈0、daily 语料 ≥0、全闸门绿、产物 +4.2KB 不增长。

## 8. 复现命令

```bash
# 环境：主树 build/lead/pyadamas（0d003c8a）；不构建编译器
W=/src/luo-proj/pyadamas; BIN=$W/build/lead/pyadamas

# 1) flag off/on 同源编译 + 输出逐字节比对（全 SAME）
PYADAMAS_INLINE_STRDICT=0 $BIN build -O2 --rebuild -o /tmp/a bench/compare/wordfreq.py
PYADAMAS_INLINE_STRDICT=1 $BIN build -O2 --rebuild -o /tmp/b bench/compare/wordfreq.py
/tmp/a > /tmp/a.out; /tmp/b > /tmp/b.out; diff /tmp/a.out /tmp/b.out

# 2) callgrind Ir（同 N；PROGRAM TOTALS 行）
valgrind --tool=callgrind --callgrind-out-file=/tmp/wf.off.cg -q /tmp/a >/dev/null
valgrind --tool=callgrind --callgrind-out-file=/tmp/wf.on.cg  -q /tmp/b >/dev/null
grep -m1 '^summary:' /tmp/wf.off.cg /tmp/wf.on.cg

# 3) 墙钟 A/B（交替/BURST/多轮中位）
PYADAMAS_BIN=$BIN BURST=20 bash tools/flagbench.sh PYADAMAS_INLINE_STRDICT 'bench/daily/*.py' 15
PYADAMAS_BIN=$BIN BURST=5  bash tools/flagbench.sh PYADAMAS_INLINE_STRDICT realistic 9

# 4) 闸门（flag-on；--no-build 跳过编译器构建）
PYADAMAS_INLINE_STRDICT=1 PYADAMAS_BIN=$BIN SUITE_BUILD_DIR=/tmp/gfix bash tools/checkall.sh --no-build --full
PYADAMAS_INLINE_STRDICT=1 PYADAMAS_TEST_FILTER='*dict*' PYADAMAS_TEST_JOBS=6 \
    bash tests/run_tests.sh /tmp/gfix $BIN

# 5) ASan 抽例
PYADAMAS_INLINE_STRDICT=1 $BIN build --asan -O1 -o /tmp/s tests/run/inline_dict_smoke.py
ASAN_OPTIONS=detect_leaks=0:halt_on_error=1 /tmp/s
```

## 9. 未验证与负结论

- **未验证**：`-O3` 档 flag-on 的交互（O3 默认另开 INLINE_OPT/BORROW_OPT/LIST_SUFFIX）；
  Win64 目标 flag-on 的**运行期**（checkall win64 闸门在 flag-on 下已过：asm 8 例/COFF 3 例/wine 实跑 12 例）；
  R4b 两项收口的实际收益是设计估算（§7.4），未实做。
- **perf 不可用**：本机只有 callgrind Ir，无 `instructions:u` 交叉验证；checkall 的 perf/avx512/vect 三闸门 SKIP 是环境限制，不是回归。
- **负结论**：本版实现不支持「默认开」判据 —— daily 语料无净收益（−0.04% Ir），且 int/未注解 dict 形状稳定变慢 5–8%。
  `bench/compare/wordfreq` 的 −8.9% 是真实的，但它是单点基准；按 P6 对 BORROW_OPT（obj_dispatch −32.7% 仍保持 opt-in）的同一标准，
  R4 当前也应保持 opt-in，待 R4b 收口后再默认化。

## 10. 数据存放

原始数据在 `/tmp/r4eval/`（不随分支提交）：`cg/`（callgrind 输出）、`corpus/ir.txt`（语料 Ir 表）、
`log/flagbench-*.log`（墙钟 A/B）、`log/quick-on.log`、`log/full-on.log`（闸门日志）、`probe/`、`xmod/`（探针与跨模块小程序）。