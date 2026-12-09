# 35 — R5：2-lane 向量循环的尾处理泛化（PYADAMAS_VECT_TAIL_FAST）

> 一句话：SSE2 2-lane 向量循环只覆盖偶数个元素，余 1 个元素原本走「逐元素全检查」
> 的标量体；R5 把向量循环体按 **hi-only** 模式再发一次（两个 lane 按 [n-2, n-1]
> 计算、只保留 lane1 的写），复用入口已证完的 len/kind/负索引/别名守卫，把这条尾
> 从「标量代价」降到「一个向量体的代价」。开关默认开，`=0` 与改动前逐字节相同。

## 0. 问题与判据

向量循环每轮消费 2 个 lane，退出时余 `trip mod 2` 个元素（0 或 1）。原实现对余 1
的走 `jmp cond → 回体块 → 入口守卫 j+1<n 失败 → 跳标量尾`：标量尾是 lowering 的
栈式体，每个 `index.get/set` 都要 kind + 边界 + 负索引检查（nbody 内层 j 循环
实测每元素 ~325 条指令，2-lane 覆盖不到）。

判据（`Loop::tf_ok()`，全部是 IR 结构/寄存器分配结果）：

1. `!has_stride`（不变量步长形状，lane 是 q / q+p，退出条件不同）；
2. 非 packed 浮点累加（`PYADAMAS_VECT_FASTFLOAT` 关闭时才启用）；
3. 有 map 写时需要高 lane 抽取 scratch（SCATMP）；
4. int 归约需要 HSCR（出口水平求和前是死值）；float 归约共享 expr 时需要 FSCR；
5. 发射点再收紧：`!avx_int`（不启用 4/8-lane AVX2/AVX-512 段；它们的退出/余数
   约定不同，余数仍走标量）。AVX-512F 纯浮点 map 段不冲突：它在 `pa_cpu_avx512==0`
   时先跳 2-lane 循环，自己的退出按 8 的倍数取整后跳标量尾。

**语义论证**（对任意程序成立，不依赖基准/形状）：

* 入口守卫已证：对每个基址键 `0 <= coef*(n-1)+inv+off_max < len`、`inv+off_min >= 0`、
  `j >= 0`、`coef >= 0` → `index(j)` 对 `0 <= j <= n-1` 单调非负且在界内。
  `j-1 = n-2 >= 0`（入口分派处额外要求 j != 0），所以 **lane n-2 的读也在界内**。
* lane0（= n-2）的读不改变内存；lane0 的所有写（MapStore/AccStore/RedStore）在
  hi-only 模式下**不发射**，所以 hi 体对内存的唯一影响 = lane1（= n-1，恰好是
  尚未处理的余数元素）的写，与该元素单独走标量体逐位一致（同一份运算序列，
  同一 lane 顺序；float 归约保序：e0 已在上一对里加过，hi 体只加 e1）。
* sqrt 的负数守卫在 hi 体里指向 `tf_redo`（把 JREG 恢复成 n-1 再交原标量尾）：
  lane1 的值域与它上一次被处理时完全相同，实际不会触发；真触发时语义原样。

## 1. 实现

* `backend/vect_planner_body.cpp`（新）：`VectPlanner::Loop::emit_body(bool hi_only)`，
  从 `vect_planner_loop.cpp` 整段搬出的 SSE2 2-lane 循环体发射；`hi_only` 只改三处
  （MapStore/AccStore/RedStore 的写）与 sqrt 的失败标签。loop.cpp 因此回到 1200 行
  以内，从 `tests/check_size.sh` 的 ALLOW_FILES 移除（清单只能删不能加）。
* `vect_planner_loop.cpp`：入口守卫 `jge` → `jg`（trip==1 也进守卫+setup）；setup 后
  加 trip 分派（`j+1 == n` → tf_odd）；成对循环退出后加 `j+1 == n` 检查 → tf_odd；
  归约出口前加 `tf_red` 标签；末尾发 hi 体 + `tf_redo` 回退桩。全部新发射点都在
  `if (L.tf)` 内 → `=0` 零字节发射。
* 缓存键：`PYADAMAS_VECT_TAIL_FAST` 进 `driver/build_cache.cpp` 的 codegen 指纹；
  `tools/config_registry.def` 登记（codegen=1, cache=key）。

## 2. 实测（asm 手工探针，验证设计与收益）

口径：`build/lead/pyadamas asm -O2 bench/compare/nbody.py` 的产物，手工把设计
（入口 trip==1 分派 + 成对退出 hi 尾）打到内层 j 循环（bb10）上，`as` + `cc` +
`build/lead/rt.o` 重新链接；Ir 用 callgrind `PROGRAM TOTALS`（同链接基准）。

| 版本 | Ir | 相对 | 输出 |
|---|---|---|---|
| 基线（cc 链接） | 94,654,167 | — | -928502048 ✓ |
| 探针（内层 j 循环 hi 尾） | **77,854,143** | **−16,800,024（−17.75%）** | -928502048 ✓ |

模型：每外层步 2 次标量尾进入（i=1 的 trip 3 → 1 对 + 1 余；i=3 的 trip 1 → 0 对
+ 1 余），共 10 万元素；hi 尾把每元素 ~325 条降到 ~100 条（向量体 110 条减 3 条
e0 归约/3 条 lane0 写，加 leaq/subq/addq 与分派 ~8 条）。

注意：本次只对**内层 j 循环**做了探针验证；`for i in range(5)` 更新循环（bb13）
标量体只有 ~60 条/元素，hi 尾（~50 条 + 分派）在那里接近打平，收益需 lead 侧实跑
确认（若退化，后续可按标量体成本估计对简单体收窄；`=0` 是现成逃生口）。

## 3. 闸门与风险

* 本分支**未构建编译器**（R5 分工：lead 唯一构建者），只做了 `-fsyntax-only`
  （两个新/改 TU 均 0 诊断）、`tests/check_size.sh`（文件规模通过）、
  `tools/check_config_registry.py`（OK，无缺文档告警）、`tools/check_doc_numbers.py`（通过）。
* 待 lead 验证：build、默认/`=0` 双闸门、difftest、nbody/spectral 与其它 10 用例 Ir。
* 风险点：hi 体是第二次发同一份循环体（代码体积 +~1 个向量体，只在守卫通过后可达）；
  `tf_redo` 是防御性路径（值域论证上不可达）。