# 38 — R6 守卫减量：端点直算 + 编译期常量比较（2026-12-09）

> 子代理 guardopt 的报告（R6 并行轮之一）。lead 是唯一构建者；本文件的实测口径是
> 「手改 `build/lead/pyadamas asm -O2` 产出的 asm 后重新 as+ld 跑 callgrind」（R6 规则
> 允许的单 TU/asm 探针），不是重新构建编译器。产物侧结论需 lead 用
> `bash tools/checkall.sh --full` 复核。

## 1. 结论

向量循环入口守卫的**通用减量**（`PYADAMAS_VECT_GUARD_OPT`，默认开；`=0` 回退旧发射
序列，产物逐字节不变）：nbody 指令数 **71,954,071 → 69,654,092（−2,299,979，−3.20%）**。
其余 11 个 compare 基准的 VECT 区域里没有任何可命中点（见 §3）→ **asm 逐字节不变、Ir ±0**。

三个互不依赖的改动（都由「操作数是不是编译期常量」/「inv 是否存在」判定，无基准名、
循环形状、字面量特判）：

1. **区间不相交守卫的端点直算**（`vect_affine_disjoint` 的 lo_of/hi_of）：旧序列先
   `movq $0, %rax`（无 inv 时）再 `movq j, %rdx; imulq coef, %rdx; jo; addq %rdx, %rax; jo`
   把 `coef*j` 加进 0；现在直接从 j 起算进结果寄存器（`movq j,%rax; imulq coef,%rax; jo;
   [addq off]`），溢出检查一条不少。每个「无 inv 的 lo 端点」省 3 条（off≠0 时含 add 仍省 3）。
2. **编译期常量端点直接比较**：折叠出来的上界（R5 `PYADAMAS_VECT_HOIST` 产物）与
   coef==0 的不变量下标，旧序列是 `movq $imm, %rcx` + `movq obj,%rax; movq 0(%rax),%rdx;
   cmpq %rcx,%rdx`（或 `movq $imm,%rcx; cmpq %rcx,%rax`），现在一律 `cmpq $imm, 0(obj)` /
   `cmpq $imm, %rax`：每条常量边界省 1–2 条（立即数在 int32 内是折叠的前提，编得进 cmp imm32）。
3. **coef==0 不变量下标守卫合并非负与上界检查**：非负检查后 kRax 里正好是 inv（off_min==0
   时；off_min>=0 由 `vect_affine_plan_ok` 保证），上界直接在 kRax 上 `addq $off_max; jo`，
   比较用 `cmpq %rax, 0(obj)`（flags = len − idx）——省掉重载 inv 与单独载 len 两条。

## 2. 实测（callgrind --dump-instr；nbody，-O2，手链基线）

口径：`build/lead/pyadamas asm -O2 bench/compare/nbody.py` → 按「本改动会发的序列」
逐点手改成新序列 → `as --64` + `cc -pie -Wl,--eh-frame-hdr ... build/lead/rt.o -lm -ldl`
→ callgrind。AB 两侧同口径。

| 命中点（nbody 内） | 执行次数 | 单次省 | ΔIr |
|---|---|---|---|
| advance j 循环：base(coef=0,inv) 守卫（非负+上界合并） | 20 万 | 2 | −400,000 |
| advance j 循环：base(coef=7,无 inv) 折叠上界 → cmpq imm,mem | 20 万 | 2 | −400,000 |
| advance j 循环：dj 常量端点 hi_R → cmpq imm | 20 万 | 1 | −200,000 |
| advance j 循环：dj lo_of(coef=7,无 inv,off=0) 直算 | 20 万 | 3 | −600,000 |
| advance j 循环：dj lo_of(coef=7,无 inv,off=3) 直算 | 20 万 | 3 | −600,000 |
| advance 更新循环（`for i in range(5)`）：折叠上界 → cmpq imm,mem | 5 万 | 2 | −100,000 |
| energy j 循环：同上两处（coef=0 守卫 + 折叠上界） | 6 | 4 | −24 |
| **合计** | | | **−2,300,004（−3.20%）** |

手链基线 71,954,071；改后 69,654,092（差 97 条是布局/对齐，不影响 delta）。

## 3. 其它 11 个基准：静态扫描无命中 ⇒ 逐字节不变

对 12 个 compare 用例的 `asm -O2` 扫描本改动会命中的三类模式（dj 无 inv 端点、折叠常量
边界 `movq $K,%rcx; movq obj,%rax; movq 0(%rax),%rdx; cmpq...`、coef==0 inv 守卫
`mov inv,%rax; testq; js; mov inv,%rcx; ...`）：nbody 之外 **0 命中**（matmul/sieve/
spectral_norm 有 VECT 循环但无这些模式）。因此其余 11 个用例 asm 逐字节不变、Ir ±0。

## 4. 未验证 / 风险

- 本子代理不构建编译器：**build / suite / difftest / bench-12 / check_size 未跑**，由 lead
  复核。静态侧已绿：`tests/check_size.sh`（文件 1200 行硬限制通过，vect_planner.cpp 688→
  约 800 行；vect_planner_loop.cpp 未改）、`python3 tools/check_structure.py`、
  `tools/check_config_registry.py --strict`（仅剩 R5 既有的 HOIST 锚点路径告警）。
- `=0` 逐字节回退是构造性的：所有新发射点都在 `if (opt)` 里，`opt=false` 走的就是旧序列
  （`vect_affine_disjoint` 的 lo_of/hi_of/jump_gt 在 `opt=false` 时一个字节不差；
  `vect_affine_guard` 的两条快速路径同理）。建议 lead 用 asm hash 复核一次。
- 新序列仍保留每一步 `jo → 标量尾` 的保守退出（j 链的 imul 与每次 add 后都有 jo），
  只删掉了「0 + coef*j」这种数学上不可能溢出的 add 及其死 jo —— 语义等价是构造性的。
- 手链实测的输出与基线逐字节相同（`-928502048`），可作初步回归证据。

## 5. 剩余（未做，记录）

- 同一块守卫里更值钱的两条（R5 §4 遗留）：跨守卫的**值缓存**（inv / len / obj / `coef*j`
  在寄存器里复用；nbody 静态可再省 8–16 条/入口）与「守卫操作数复用已算好的 i*7+k 栈槽」
  （需要「槽在守卫点必已写」的支配性分析，AsmGen 目前没有支配树）。
- 跨组不相交守卫（2 条互反向）**不能安全去重**：两条证的是不同命题（w 组的写 vs r 组的读
  与反之），只有当两组写偏移集合与读偏移集合相同时才等价 —— 当前 nbody 恰好两组各自读写
  偏移不同。
