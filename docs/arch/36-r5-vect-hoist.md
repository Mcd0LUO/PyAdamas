# 35 — R5 vecthoist：向量循环入口守卫 setup 的提升（2026-12-09）

> 子代理 vecthoist 的报告（R5 并行轮）。lead 是唯一构建者；本文件的实测口径是
> 「手改 build/lead 产出的 asm 后重新 as+ld 跑 callgrind」（R5 规则允许），不是
> 重新构建编译器。产物侧结论需 lead 用 `bash tools/checkall.sh --full` 复核。

## 1. 结论（先说负的）

**「把入口守卫整段跨外层 LICM」不可行，也不是主要收益来源。** 两条硬事实：

1. **频率不划算**：nbody advance 的内层 j 循环（`for j in range(i+1,5)`，trip 4/3/2/1）
   入口守卫块每次*全量*进入 15 万次（i=0/1/2 的首轮）；而直接外层 i 循环体执行
   25 万次 —— 把守卫提到直接外层是**净亏**。真正更外层（steps 循环）只有 5 万次，
   要跨两层 hoist。
2. **内容不划算**：入口前缀实际执行约 76 条指令/次，其中依赖外层归纳变量
   （`inv = i*7`，出现在每条仿射上界和每侧跨组不相交判据里）或内层归纳变量 j 的
   占绝大多数；跨两层仍不变、且能省掉的只有 kind/len/data 指针/不变量广播约 7 条/次
   → 上限 ≈ 7 × (15万−5万) ≈ 0.7M（0.7%），还要先加「发射前预扫描 + 跨外层暂存」
   架构（当前 AsmGen 单遍 RPO 发射：祖先块在体块之前已发完，帧布局在块发射前定死，
   没有 patch 机制）。**判负，不实现。**

## 2. 落地：守卫 setup 的编译期提升（`PYADAMAS_VECT_HOIST`，默认开）

守卫上界 `value = coef*(n-1) + inv + off`（要求 `value < len`）里，当循环上界 n 是
编译期立即数、且该基址没有运行期 `inv` 时，整段是常量；原实现每个入口现算
`movq n → imul coef → jo → add (off-coef) → jo`。现在折成一条 `movq $const`。

- 判据通用：只要求 `n_op` 是 Imm（`range(字面量)` 形状），无基准名/循环形状/字面量特判。
- 正确性（构造性）：inv 不存在的守卫里原序列每一步都 `jo` 跳标量尾，且操作数全是
  编译期常量 ⇒ 是否溢出与运行期无关 ⇒ 某步溢出 ⇔ 原码运行期必跳标量尾 ⇒ 折成
  无条件 `jmp tail` 逐条等价。为避免改变「中间溢出即保守退出」的时机，**inv 存在时
  不折**（只折编译期可完全定值的那一半）。
- 回退：`PYADAMAS_VECT_HOIST=0` → 判定全返回 kNoFold → 发射序列与旧版逐字节相同。
  已进 `tools/config_registry.def`（stable/on/key）与 `src/driver/build_cache.cpp` 缓存键。
- 实现在新文件 `src/backend/vect_hoist.{h,cpp}`（纯判定，发射点仍留在
  `vect_affine_guard` / `vect_affine_disjoint`；不增加 `vect_planner_loop.cpp` 行数）。

## 3. 实测（callgrind --dump-instr；nbody，-O2）

口径：取 `build/lead/pyadamas asm -O2 bench/compare/nbody.py` 的汇编，按「本改动会发的
序列」逐点手改成 `movq $34/$33, %rcx`，`as` + `gcc -pie ... build/lead/rt.o -lm` 链接后
与未改版本同跑 callgrind 对比。手链版本基线 94,654,134 Ir（build 子命令基线
94,540,936，差 0.12% 是链接/启动差异，AB 两侧同口径故不影响 delta）。

| 折叠点（nbody 内） | 执行次数 | 单次省 | ΔIr |
|---|---|---|---|
| advance j 循环：base(coef=7,无 inv) 上界守卫 | 15 万 | 4 | −600,000 |
| advance j 循环：跨组不相交 hi_of（写法 B） | 15 万 | 7 | −1,050,000 |
| advance j 循环：跨组不相交 hi_of（写法 C，本数据不执行） | 0 | 7 | 0 |
| advance 更新循环（`for i in range(5)`）上界守卫 | 5 万 | 4 | −200,000 |
| energy j 循环上界守卫 | 3 | 4 | −12 |
| **合计** | | | **−1,850,010（−1.955%）** |

预测（未在本轮实测，需 lead 复核）：nbody 94,540,936 → **≈92.69M（−1.96%）**。
其余 11 个 compare 基准：VECT 区域里没有可折点（扫描 12 个用例的 VECT 区域，只有
nbody 有 5 处）→ **asm 逐字节不变、Ir ±0**。

## 4. 未验证 / 风险

- 本子代理不构建编译器：**build / suite / difftest / bench-12 / check_size 未跑**，由 lead 复核；
  静态侧已绿：`tests/check_size.sh`（含 check_layers / docs_links / pass_order / doc_numbers /
  config_registry --strict / gen_rtfn）、`python3 tools/check_structure.py`。
- 纯算术判据带编译期真值表（`src/backend/vect_rules_test.cpp` 的 static_assert：34/33/7/−7、
  n 超 int32 不折、coef*n 溢出 → 无条件 jmp、结果超 int32 不折）；这些 static_assert 在
  每次构建时由编译器验证，等于「无编译器构建条件下的单测」。
- `=0` 逐字节回退是构造性的（同一发射函数只多一个判定）；建议 lead 用 asm hash 复核一次。
- 折叠后 `jo` 消失，只影响 jcc 的微架构行为，不改变控制流语义（溢出必败分支被
  等价替换为无条件跳转）。`kAlwaysBail` 在当前调用方约束（coef ≤ 2^24、n 在 int32 内）
  下不可达，纯防御；真值表里用违反约束的输入覆盖该分支。

## 5. 下一步（同一块 12.9M 里更值钱的东西）

- **守卫操作数复用（预计 2–4M）**：advance 的 i 循环体已经把 `i*7+1..6` 算好存进
  栈槽，内层守卫却用 `movq 480(%rsp); addq $k; jo` 重算一遍（每入口约 4 处），且
  `7*(n-1)` 还重复算 3 次。把守卫的仿射操作数接到已存在的 vreg 槽上是纯收益。
- **跨组不相交守卫去重**：4 个块（约 50 条）里 `7*j`、`inv`、`coef*(n-1)` 反复重算；
  4 个块共享 6 个值，CSE 后约 17 条。
- 内层标量尾 masked 化（另一 R5 主题）预计更大。
