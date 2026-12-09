# 47 — R10 结果：对齐/立即数/短串快路径、M>1 网络、PCH 评估（2026-12-10）

> 五路并行：① 入口对齐 + FWD_GLOBAL 默认开 + 向量常量散射 + append 立即数；② 循环头对齐收紧；③ SSO concat/rc 快判/短键比较；④ M>1 网络 fd 等待集私有化；⑤ PCH 二级方案 + module_io 拆分。
> Ir：sieve **−15.44%**、wordfreq **−11.84%**、nqueens **−8.20%**、fib **−6.04%**、matmul −2.04%、fannkuch −1.91%，其余 ±0.1%。

## 0. 闸门

- full：suite **764/0**、difftest **695/0**、cache_key 48/48、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 764/0**（本轮改了 runtime RC/分配与 vthread）。
- M=8 网络压测 5/5 通过（另：既有 no-GIL 退出期 VT 生命周期竞态 ~2% 偶发，非本轮引入，已记录）。

## 1. 指令数（R9 → R10）

| 用例 | R9 | R10 | 变化 | 归因 |
|---|---|---|---|---|
| **sieve** | 13,066,156 | **11,049,227** | **−15.44%** | FWD_GLOBAL 默认开（−1.0M）+ 向量常量散射 imm store（−0.52M）+ append 立即数（−0.50M） |
| **wordfreq** | 120,804,990 | **106,504,596** | **−11.84%** | SSO concat 一次分配就地拷贝、rc_dec 快判、短键 4 字节块比较 |
| **nqueens** | 273,583,868 | **251,163,229** | **−8.20%** | 循环头对齐只给条件分支结束块（去掉 fall-through 前的执行 nop） |
| **fib** | 116,665,174 | **109,616,010** | **−6.04%** | 入口标签放到 `.p2align` 之后（每次自调用不再执行对齐 nop）+ FWD_GLOBAL |
| matmul | 10,557,325 | 10,341,460 | −2.04% | append/立即数（1 处） |
| fannkuch | 34,827,307 | 34,161,925 | −1.91% | append 立即数 |
| fasta / binary_trees | — | — | −0.35% / −0.09% | 同上 |
| 其余 | — | — | ±0.01% | — |

## 2. 对齐与立即数（`PYADAMAS_FN_ALIGN` / `PYADAMAS_ALIGN_COND` / `PYADAMAS_VECT_IMMSTORE` / `PYADAMAS_APPEND_IMM`，默认开）

1. **入口标签对齐**：`.LfN` 原先排在 `.p2align 5` 之前，每次 call 先执行填充 nop；改到对齐之后。fib(32) 约 7.05M 次自调用，Ir −7.05M。这也修正了 R7「FWD_GLOBAL 让 fib +6.06%」的归因——那是布局假象，FWD_GLOBAL 现已默认开（sieve −1.0M）。
2. **循环头对齐收紧**：回边目标块只有「以条件分支结尾且非 fall-through」才 `.p2align 5`；nqueens 去掉了每轮 3 条执行 nop（21.6M Ir）；其余 10 例 ±0。
3. **向量常量散射写**：跨步/散射写编译期 int 常量时 `movq $imm, m64` 替代 `movsd+movhlps+movsd`（每 2 lane 3→2 条）。
4. **append 立即数**：`list.append(常量)` 快路径直接立即数写元素。

## 3. 字符串剩余（runtime，默认生效，无新开关）

- `pa_str_concat` 结果 ≤7 字节：一次分配 + 就地字节拷贝 + pub 相加，省 2 次 memcpy PLT + str_seal_n。
- `strdict_key_eq` 短键 4 字节块比较（前缀 4 + 末尾 4 重叠覆盖，只读 [0,len)）。
- `pa_rc_dec_slow` SSO 串归零释放入口快判（exact-RC 叶子 + rc==1 + 非收集期/非原子/无 weak），直接挂回 str_pool 第 4 档。
- 新用例 `str_concat_sso_boundary.py`（0–10 长度边界、7/8/9、拼接串当 dict 键、非 ASCII pub、churn）。
- 小回归（如实记录）：queue_sim +0.43%、sort_struct +0.18%、binary_trees +0.20%、fannkuch +0.18%——来自 rc 入口 3 条比较，非 concat/短键。

## 4. 并行网络 IO M>1（runtime/rt_vthread.c）

- **根因**：`vt_poll_fds/vt_poll_vts/vt_poll_n` 是全局单例却只在 M0 poll，M>1 各 worker 在 `pa_vt_wait_fd(_nowait)` 无锁并发 add/remove → 丢条目（挂死）/错位（唤醒错 VT、double resume → 段错误）。
- **修法**：等待集按 M 私有（`PaVtM.poll_*`）；run queue 全局 cond 改 per-M `q_lock/q_cond`，只 signal home M（join/退出仍全局广播）。
- **实测**（M=8，taskset，5 次中位）：pp 1 对 **1.90×**、pp 8 对/32 对（master 全挂死）→ 21.2/46.2ms、stream 4KB **1.52×**、UDP 1 对 **1.40×**、fan-in **4.1×**；M=1 与 master 噪声内。
- 新用例 `net_mn_pp.py`（已入 suite，ran ok）。

## 5. 编译速度：PCH 评估（默认关）与 module_io 拆分

- **PCH 二级方案**（`-DPYADAMAS_PCH=ON -DPYADAMAS_PCH_PROJECT=ON`，默认 OFF）：41 std 头 + 16 高扇入项目头。单 TU `-fsyntax-only`：call_method −40.7%、builtin_sigs −46.7%、lower/method −44.0%、main −45.4%；215 TU 并行口径中位 **−23.4%**（语法 CPU −24.9%）。PCH 构建成本 20–24s ⇒ 盈亏平衡并行度 ≈5.6：**J≤5 净赚，J=8 在边界，J≥16 净亏**。默认 OFF 不变。
- **`ir/module_io.h` 拆分**：218 TU 预处理 −1.05%，时间 A/B 在 ±0.4% 噪声内 → 无速度学收益，属头文件账目清理。
- **负结论**：std-only PCH 在当前头文件卫生后（R9 之后）并行口径 +13.7%，旧「PCH −7.5%」不再成立。PCH 与 ccache 互斥。

## 6. 四语言基准（R10 收尾，`--repeat 5`，loadavg 5.2 起但整轮波动大）

墙钟受负载噪声影响大（同二进制相邻两轮可差 2×），**以 Ir 为准**。收尾读数：sieve 7.1ms（Go 8.2）、wordfreq 18.5（Go 22.7）、nqueens 94.1（Go 64.5）、collatz 31.1（Go 15.2，噪声）、matmul 2.8（Go 9.0）、fasta 2.6（Go 4.0）、nbody 19.1（Go 19.6）。

## 7. 下一步

1. nqueens 剩余：热版 `row+c`/`row-c+n` 被冷版 checked loop 抢走寄存器（需冷块加权/版本元数据，架构改动）；ilv 守卫 48.8M（17.8%）是下一个大头。
2. sieve：append-fill 惯用法（新 RtFn + IR pass，估 −40% 但风险最高）；AVX2 跨步散射（估 −0.5M）。
3. collatz 每轮 3 条 jmp：块重排/尾复制（改全部 12 例布局，需 abbench 多轮）。
4. 编译速度：PCH 在 J≤5 环境实测 clean build（或降构建 -O 拍板）。
5. 网络：no-GIL 退出期 VT 生命周期竞态（既有，~2% M=8）根因定位。
