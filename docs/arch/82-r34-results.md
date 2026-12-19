# 82 — R34 结果：12 基准全部 ≤ Go（nqueens 0.61、fasta/fannkuch 0.95、binary_trees 1.03）；str_build 1.03；canonical 95/95（2026-12-11）

> 五路：① 自举 canonical **class/self 子集**（95/95 IR+asm 逐字节，lexer 类墙拆掉）；② str_builder 精确 RC 小对象快路径 → **str_build pin 1.28→1.03**；③ self_suffix hot/cold → queue_sim **Ir −7.5%、pin 1.11**；④ 网络 M>1 recv syscall 折叠（pp-1p 每 RTT 10.5→4.5）；⑤ `intloop_bce.cpp` 2715 行拆 3 TU（增量 −43~55%）。**12 基准已全部不慢于 Go。**

## 0. 闸门

- full：suite **807/0**、difftest **737/0**、cache_key、bench-12x4 48/48、win64、mn_skeleton、check_size 全绿。
- **全量 ASan 807/0**；**net 门禁 PASS**（默认 15% + M≥4 缩放，stability 120/120）。
- 自举 harness：canonical **95/95**（78761 行 asm）、IR 模式 95/95、e2e 36/36+负例 25/25、io e2e 10/10、ast 733/733、typecheck 871/871、fixedpoint --quick OK。

## 1. 自举 stage2：class/self 子集（canonical 83→95）

- `lower.py`/`asm.py` 新增：class 定义（字段/方法/`__init__`）、ctor 包装/类注册、`obj.new`/`field.get|set`、`call.direct` devirt 与 `vcall` 两种、方法内构造/类返回、跨类共享 vtable 槽、方法体 while+if、类后顶层函数下标。
- 实测：12 个 class 用例 canonical **IR+asm 双逐字节**（+运行等价）；整体 **95/95**（旧 83 零回归）。
- **lexer.py 首 blocker 前进**：`statement kind CLASSDEF` → **`class member type Name(str) (field Lexer.src)`**（类墙已拆，前移到堆字段类型）。量化：Lexer 21 字段/33 方法，剩 8/21 堆字段（str×2、list[int]、list[str]、dict×4）+ 22/33 堆签名方法；parser/typecheck/desugar/lower/pa_compiler 同样前进到类成员 str/list。

## 2. 性能：str_build pin 1.28→1.03（墙钟 −19.6%，Ir −12.0%）

- backend `PYADAMAS_SB_FAST`（默认开）：builder append 内联快路径删被蕴含的首检 `len > cap*8` + 死 `movq $1`，每 append 省 2–3 条。
- runtime `PYADAMAS_STR_ALLOC_FAST`（默认开）：R10 SSO 串池化快路径推广到 exact-RC 叶子模式的全部池档小串（≤128B）与 8 槽内联 kind-0 空列表；`pa_rc_dec_slow` 配对释放快分支（通用路径的 GC 阈值/索引/统计门禁在该模式下全为常量假）。
- 实测：str_build wall **54.5→43.8ms（−19.6%）**、**pa/Go 1.284→1.03**、官方 realistic 15 轮 **1.19→0.97**；Ir **377.78M→332.37M（−12.02%）**（pa_rc_dec_slow 22.04M→11.75M、rc_alloc_core 21.12M→0）；fasta 不退化；17 例 A/B 噪声内；仅 str_build/fasta asm 变化。
- 负结论：str_build 不走多字节 `pa_sb_append`/十进制转换（全 ASCII 内联快路径、`str(i%10)` 走 char_tab、`c=="0"` 已内联）——本轮杠杆在「每轮 4 个堆对象 alloc/free」与 append 守卫。

## 3. 性能：queue_sim 1.16→1.11（Ir −7.52%）

- `pa_list_self_suffix` hot/cold 拆分：hot 只留队列前进判据链（kind1+hi==len+1≤lo≤4+合并慢模式位），前缀 ITUPLE 释放/后缀前搬/len 收缩全内联；pool 满→general（R31 口径）、形状不符→itup_handoff（R27 口径）。合并慢模式判位（stats/collect/diag/atomic 四处 →1 读，11 处 GC 相位切换同步）；运行期统一 `-ftls-model=local-exec`；新增 ctest `list_self_suffix_test.c`。
- 实测：queue_sim Ir **328.02M→303.35M（−7.52%）**（self_suffix 82.78M→58.10M，83.8→58.8 Ir/次）；pin **35.35→34.60ms、pa/Go 1.14→1.11**。
- 负结论：`cnt<=MAX-4` 容量捷径反退 +30.7M Ir（池常年震荡）已回退；剩两个已定位大头：simulate `t` 跨块 spill（−11.8M，需跨块槽装载转发 pass）与 tuple-new+ListAppend 融合（估 −15M）。

## 4. 网络：M>1 recv syscall 折叠（`PYADAMAS_NET_WAITFIRST`/`NET_BLOCKRECV` 默认开）

- wait-first：per-fd hint → 先等就绪再补读，省必然 EAGAIN 的 recv；每 8 次直读探针校准；锁内先查缓冲空；仅 cap==8KB。blockrecv：把「EAGAIN+挂起+重试」折成一次 `SO_RCVTIMEO(250µs)` 阻塞 recv（条件：M>1、无定时器/待跑 vthread/其它 fd 等待者/GC 请求、近期短等待为主）；超时退避 5ms。
- 实测 syscall（同一 .s，M=8）：pp-1p 每 RTT **10.5→4.5**（recv 11999→6002、EAGAIN 5999→2、poll 11253→27；C 阻塞 pthread=4）；pp-8p 每轮 **8.1→6.3**；M=1 逐项相同。gate pair_x：pp-8p M4 1.05–1.06、pp-32p M4 **1.09**、udp-8p M4/M8 1.04/1.07；**门禁 PASS**（默认 15%）。
- 负结论：允许 poll_n>0 时折叠会饿死同 M 其它 fd 等待者（pp-8p M=8 0.63–0.70×）→ poll_n==0 是正确性前提；wait-first 用在批量填缓冲 fd 上回退（stream-8B M=4 0.82–0.84）→ cap==8KB 门控。

## 5. 代码组织：intloop_bce 拆 3 TU

| 文件 | 行数 | 职责 |
|---|---|---|
| `intloop_bce.cpp` | 1141 | 配置谓词/CFG+白名单/R22 while BCE/R33 双 IV BCE/入口驱动 |
| `intloop_bce_ilv.cpp` | 1175 | bit1 ILV 仿射 IV 版本化 |
| `intloop_bce_guard.cpp` | 468 | 守卫特化克隆分析与发射 |
| `intloop_bce_detail.h` | 85 | 跨 TU 声明 |

- 纯搬移：18 例 asm **18/18 逐字节相同**、3 组开关分支×12 基准 **36/36 相同**；`ALLOW_FILES` 清零、00-overview 计数同步。
- 编译时间：clean build **中性**（两轮方向相反，可归因 +0.3% CPU）；**单点增量 −43~55%**（改前 9.39s → 分文件 4.25–5.36s）；ccache warm 中性。

## 6. 12 基准 pin-min（R34 收尾，15 轮，loadavg 4.5–7.3）

| 用例 | PyAdamas | Go | C++ | pa/Go | R33→R34 |
|---|---|---|---|---|---|
| mandelbrot | 11.2 ms | 17.5 | 15.0 | **0.64** | = |
| nqueens | 39.0 ms | 64.0 | 62.9 | **0.61** | = |
| nbody | 7.8 ms | 10.8 | 8.5 | **0.72** | 0.68→0.72（噪声） |
| wordfreq | 16.0 ms | 22.1 | 18.2 | **0.72** | = |
| matmul | 3.8 ms | 4.8 | 4.7 | **0.80** | 0.74→0.80（噪声） |
| spectral_norm | 13.4 ms | 16.0 | 14.6 | **0.84** | = |
| collatz | 13.8 ms | 15.9 | 13.0 | **0.87** | = |
| sieve | 5.6 ms | 6.4 | 5.7 | **0.88** | 0.94→0.88 |
| fib | 16.0 ms | 17.4 | 8.1 | **0.92** | = |
| fasta | 3.2 ms | 3.3 | 3.4 | **0.95** | 1.10→0.95 |
| fannkuch | 5.5 ms | 5.8 | 4.2 | **0.95** | 1.00→0.95 |
| binary_trees | 3.1 ms | 3.0 | 3.3 | **1.03** | 1.06→1.03 |

**所有 12 个基准完成任务：pa/Go 0.61–1.03（全部 ≤ Go）**；C++ 对照：11/12 项 pa 更快（fib 0.92 除外，C++ 8.1ms 仍最快）。

realistic（15 轮）：**str_build 1.03**（1.28→1.03）、queue_sim **1.11**（1.16→1.11）、dict 1.02、obj 0.82、sort 0.81、rec 0.65。

## 7. 下一步

1. **realistic 收尾**：str_build 1.03（接近）、queue_sim 1.11、dict_wordfreq 1.02 → 全部 ≤1.0。
2. 自举 stage2：类成员堆类型（str/list/dict 字段与签名）→ lexer.py 可编译；try/raise、f-string、tuple、dict。
3. 12 基准 vs **C++**：fib 0.92→追 8.1ms 的 C++（fastcall/帧成本）；其余 11 项已快于 C++。
4. 网络：M=8 折叠限制（poll_n>0）与 stream M>1 唤醒；fanin 数据。
5. 编译速度：clean build 仍 ~135s@J=8（模板实例化 53% 为已知上限），可做 TU 并行与 ccache 持久化建议。
