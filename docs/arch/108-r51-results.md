# 108 — R51 结果：生产 -O2 内联链 A/B 判定（spectral_norm ×3.89、collatz ×1.078）、P3 tag ABI 收口（canonical 414/414、asm 129=IR 129）、编译速度核查（2026-12-12）

> 三轨：① **perf1**——`PYADAMAS_NO_INLINE` 生产 -O2 隔离 A/B：**inline 链是当前最大单杠杆**（spectral_norm 关内联 **Ir ×8.25 / 墙钟 ×3.89**；collatz ×1.078；其余 8/12 基准产物字节相同）；`INLINE_OPT=1` 仅 fib **−7.5%**。② **tag1**——P3 shadow tag ABI 建模（8 个 asm 段）：`iter_protocol` **IR+asm 逐字节**；canonical **414/414**、corpus **asm 129 = IR 129（无 asm-only 缺口）**。③ **speed2**——编译速度核查：clean J16 **80.7–81.9s（−19% vs R36）**、warm 1.06s；Top TU 仅占 4.9%（拆 TU 不降 clean）；fixedpoint 冷跑 131s（自举源增长）。

## 0. 闸门（合并后实跑）

- **T5（--merge --full）全绿**；**stage2 fixed-point PASS 144.3s**（P1==P2、stage2==stage3、行为等价 43/48）。
- stage1 分层 **6/6 ACCEPT**；canonical **414/414**（425,765 行 asm）；check_size/split_check 通过。
- `PYADAMAS_NO_INLINE=1` difftest 全量 **744/744** 一致（perf1 私有构建实测）。

## 1. 生产 -O2 内联链隔离 A/B（perf1，最高优先级判定）

- 新开关 `PYADAMAS_NO_INLINE=1`（默认关）：-O2/-O3 跳过 `inline#1 → rewrite_direct_calls → inline#2`；其余 pass 顺序不变；进 build_cache 键 + config_registry。**默认 -O2 产物 vs master：asm 32/32 逐字节、12 基准 exe md5 12/12 相同。**
- A/B 口径：`tools/pin_ab.py` 15 轮 ABBA 绑核三候选同轮配对（主窗 load 10.2→6.2；31 轮逆序复核窗 4.7→4.7）。
- **核心数据（NOI/BASE 配对中位，>1 = 关内联更慢）**：
  | 基准 | 比值 | 备注 |
  |---|---|---|
  | **spectral_norm** | **3.8892**（复核 3.90） | **Ir +725%**（46.3M→382.2M）、Dr×21/Dw×1144 —— 命中时是 -O2 最大单杠杆 |
  | **collatz** | **1.0779**（复核 1.0782） | Ir 仅 +1.06%、Bcm 不变（call/ret 周期成本/代码位移未拆） |
  | matmul / binary_trees | 1.0055 / 0.9999 | Ir +3.05% 墙钟无感 |
  | 其余 8/12 | 0.9965–1.0052（A/A 噪声） | 两侧 exe 逐字节相同 |
- 12 基准合计 med 140.31→180.00ms（+28.3%），**扣 spectral_norm 仅 +0.73%**；realistic 6 例 Ir 差 ≤0.55%、墙钟 ±1%（dict_wordfreq/obj_dispatch/str_build 关内联两窗同向略快 0.35–1.5%，布局级）。
- 参照 `INLINE_OPT=1` vs 默认：**仅 fib 0.9244（−7.5%）**，其余 ±0.5% 噪声。
- **结论**：(a) inline 链在 12 基准不是普遍杠杆（8/12 产物字节相同），但对 spectral_norm/collatz/fib 系真实收益巨大；(b) 继续深化内联（INLINE_OPT）只对 fib 有效 → 值得考虑 -O2 默认化（R52 复测拍板）；(c) **slot forwarding/unroll 与内联正交**，是否移植按 R50 oracle 命中面逐项评估。
- 闸门：`--merge --full --base 6ba6bf5e`（T5）全绿 TOTAL 11:37（suite 814/0、difftest 744/0、fixedpoint、cache_key、bench-12x4 48/48、selfhost 5 项、netbench、pin）；SKIP=avx512_vect/vect-variants/perf-baseline（无 CAP_PERFMON）。工时 ~31 min。
- 风险：collatz +7.8% 未拆「调用序言周期」与「对齐位移」；单机 powersave 绝对数不可跨机；spectral_norm 3.9× 是「关内联的损失」，不等于「再加深内联有收益」。

## 2. P3 shadow tag ABI 收口（tag1）

- selfhost asm 8 段建模 P3 tag ABI：tag 区分配/帧布局/prologue 清零、unknown 全局 `$t` 平行字与 Raw 列 0 tag store、LoadGlobal/StoreGlobal/StoreSlot/Mov/const tag 搬运、`pa_any_arith_t`/`pa_any_cmp_t`/`pa_any_neg_t`/`pa_any_big_binary_t` 等 tag 变体、unknown RC 三入口 tag 判别内联、unknown 槽不提升/常量不折叠/不融合。
- 解锁点：除 type_tags 外还需「零开销 try 也置 has_handlers」（槽提升 hazard 对齐，commit a7200f64）。
- 数据：**`iter_protocol` IR+asm 逐字节**（4233 行，两侧 md5 相同）；canonical **414/414**（+4 新例）；stage1 6/6；fixedpoint PASS（P1==P2 2,709,327 行）；corpus **accepted 129、IR 129、asm 129**（0 回退，**已无 IR 同/asm 不同用例**）。
- 未建模/风险：P2 `type_tags=1` ABI（`$pt` 双入口/ptag 数组/%rdx 返回 tag/probe/`_t` 内省）、tag 版 index/append、emit_tag_probe——canonical 契约仍固定 `PYADAMAS_TYPE_TAGS=0`，现语料不触发；AnyNeg/AnyBigBinary 等无 oracle 用例。负结论：本轨已无 asm 缺口，继续提 accepted 需 lower 侧（weakref WeakSet/393/361）。

## 3. 编译速度核查（speed2）

| 口径 | 历史 | R51 | 判定 |
|---|---|---|---|
| clean J16（ccache OFF） | R36 100.78s / 1581.5 CPU·s | **81.90 / 80.71s / 1291.1 CPU·s**（240 TU） | **改善 −19.3% wall / −19.0% CPU** |
| warm clean（ccache ON） | 1.55–1.79s | **1.06s**（286 hit/0 miss） | 改善 |
| 新 build 目录首轮 | fresh worktree 12.11s（口径不同） | **1.30s**（329 hit/1 miss） | 持平偏快 |
| 中位 TU 增量（touch） | R36 3.76s | 3.69–3.76s | 持平 |
| 纯注释/touch（ccache hit） | R36 0.79s | 0.59s / 49 TU 0.55s | 改善 |
| 编译器编用户程序（413 文件/遍，vs 52f8b96 编译器） | 4.13s | **4.50s** | **轻微回退 +8.8%（未归因，观察项）** |
| fixedpoint 冷跑（--no-cache） | R50 129.6/140.7s | **131.27s** PASS | 持平 R50（较 R43 +37–42%，自举源增长） |

- Top TU（clean J16）：main.cpp 12.89s、driver/check.cpp 11.65s、driver/build_units.cpp 11.28s、lower/call.cpp 10.61s、driver/build.cpp 10.46s；**Top5 仅占 TU 总时长 4.90%**，并行度 14.13/16 → 第二轮复现「拆 TU 不降 clean」。-ftime-report：parse 26–32% + 模板 16–25% + 优化/生成 52–69%。
- 建议（未实施）：① driver 头链瘦身（check/build_units/build 三 TU ~33s@J16、check.cpp 仅 423 行却 8.83s，parse+模板 51%）预期单点 −20~30%；② clean 最后 >10% 杠杆 = 构建档位 -O3→-O2 拍板（历史实测 −8~11%、生成 asm 逐字节相同），低载窗口配对复测后拍板。
- 工时 ~40 min。

## 4. 下一步（R52）

1. **INLINE_OPT 进 -O2 默认化判定**：12 基准 + realistic pin 15 轮（fib −7.5% 是唯一收益，其余 ±0.5% 噪声）→ 若无非负回退则默认化（属「逼近 C++」的 fib 差距缩小）；需 difftest 全量 + full 闸门。
2. **fib 1.85× vs C++ 专门攻坚**：结合 INLINE_OPT 默认化 + self_unroll/inline 深化，目标 fib 比值 ≤1.7；同时保留 collatz 观察项（+7.8% 内联依赖已量化）。
3. **driver 头链瘦身**（speed2 建议 ①）：check.cpp 单点 −20~30% 编译时间，属「保持编译速度」objective 项。
4. 覆盖余项：weakref WeakSet/393/361（lower 侧）；P2 type_tags ABI（按需）。
