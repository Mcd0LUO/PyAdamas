# 29 — P8 结果：R2b BCE、R4 评估、MIR P-A2、devirt 守卫（2026-12-09）

> 四路并行：R2b 任意系数仿射边界消除、R4 字符串/dict 默认化评估、MIR P-A2 收敛、devirt 2 路守卫。
> 全部合入 master（`95912a9b`）；**所有新能力默认关**，默认路径 asm 逐字节不变。

## 0. 闸门

- full：suite **761/0**、difftest **692/0**、cache_key 26/26、bench-12x4 48/48、check_size、win64、mn_skeleton。
- quick：231 ran ok / 163 difftest / 全 PASS。
- flag-on 独立验证：`PYADAMAS_BCE=1` suite/difftest 全绿；`PYADAMAS_DEVIRT_GUARD=1` suite/difftest 全绿；`PYADAMAS_MIR=1` 的 asm 与默认逐字节相同（见 §3）。

## 1. R2b：任意系数仿射的边界检查消除（`PYADAMAS_BCE`，默认关）

- 在现有版本化 BCE 上增量扩展（`src/opt/intloop_bce.cpp`）：`idx = coeff*IV + cst + Σoffs`，coeff 支持任意正常量（nbody 的 7/11）；IV 初值允许非 0 循环不变量；守卫只证 `max_idx < len`（c>0、init>=0 保证非负）；float 写把 `kind∈{0,4}` 合并成一次 `(kind & ~4)==0`；加密度/摊销门槛避免历史「低密度纯算术克隆」回退。
- **实测**（nbody N=2000 缩样，callgrind）：Ir **8.72M → 7.93M（−9.1%）**；`NO_BOUNDS=1` 上界是 −19.6%，剩余差距主要是未覆盖的循环与 kind 守卫位置。
- 负结论：spectral/nqueens 不覆盖——候选数 < 运行期门槛 2、`d2[row-c+n]` 负系数、循环含递归调用。旧 `coeff=−1` 形态在扩展开启时不再版本化（保守）。
- 技术债：文件 **1315 行** > 1200，已登记 `ALLOW_FILES`；拆分需要把 `IlCfg/IlAffine2` 等内部类型导出成内部头，记为本轮遗留。

## 2. R4 默认化评估（报告：[28-inline-strdict-default.md](28-inline-strdict-default.md)）

- flag-on 全闸门全绿（r4eval 实跑：suite 759/0、difftest 690/0、cache_key、bench-12x4）。
- `dict[str,int]` 纯赢：wordfreq Ir **−8.9%**、dict_wordfreq **−16.0%**；但非 str/未注解 dict 有固定回落税（rec_memo +8.4%、未注解 `{}` +5.0%，根因是 25 Ir/set 的非尾调用回落）。
- 语料净收益≈0（daily −0.04%），**结论：保持 opt-in**；默认化前先做 R4b（只在 key=str 且值域标量时换符号 + 回落尾调用化，25→~4 Ir）。默认切换会让 modcache 一次性全失效（约 1 分钟级）。

## 3. MIR P-A2（默认关；从「慢」拉回「不慢」）

- 两道 per-function 安全门槛：循环内 fallback 或 fallback 密度 >5% → 回退旧路径；含回边 + FP 数组访问 → 回退（不抢默认向量化）。`PYADAMAS_MIR_AGGRESSIVE=1` 可关门槛做 A/B。
- 验证：nbody/spectral 的 `PYADAMAS_MIR=1` asm 与默认 **sha256 完全相同**（函数全部被门槛挡回），Ir 相等；默认 asm 不变。
- 首版 +44%/+79% 的根因（实测，不是猜测）：① 向量化丢失是主因（spectral 内层 SSE2 2-lane + eval_a 内联；nbody `.Lvect` 丢失）；② 热槽提升丢失（nbody FP 变量由 xmm8–11 常驻退化为全内存，spills 127）；③ fallback 里旧发射器看不到 MIR 立即数折叠（`//2` 从 sarq 退化 idiv）。
- 下一步：按块细粒度「回退旧发射器」而不是整函数门槛，或把向量化接进 MIR，才谈收益。

## 4. devirt 2 路守卫（`PYADAMAS_DEVIRT_GUARD`，默认关）

- 闭包内槽恰好 2 种实现、两候选都是小方法时，IR 标注 `guard_fn0/1`；后端发射「比较实现指针 → 命中直调 / 失配回退 vcall」，装填/spill/EH 与既有 vcall 逐条一致；A/B 规则同时生效。
- 覆盖：tests/run 469 个 VCall 点 → A 55.4% + B 35.0% + 守卫 6.0% = **96.4%**。
- 负结论：bench 执行收益≈0（obj_dispatch 的 `area()` 是整数叶子，已被叶子内联覆盖；其余是冷构造），保持 opt-in。

## 5. 状态

- master `95912a9b`；216 cpp / ~101.5k 行；`typecheck.h` 扇入 41/216；AsmGen 字段预算 60（P6 记）。
- 文档：26（MIR 设计）、28（R4 评估）、29（本文）。
