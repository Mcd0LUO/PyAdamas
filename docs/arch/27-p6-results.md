# 27 — P6 结果：devirt、P0 三项、R4/R2 原型与 MIR 首版（2026-12-09）

> 五路并行：devirt 静态接收者特化、P0 剩余三项、R4 字符串/dict 快入口、R2 list 内联复核、P-A MIR/RA 原型。
> 全部合入 master（`65363a7f`），**所有新能力默认关**，默认路径 asm 逐字节不变。

## 0. 闸门

- full：suite **754/0**、difftest 685/0、cache_key 26/26、bench-12x4 48/48。
- quick：231 ran ok / 163 difftest / 23?（详见运行日志）。
- `PYADAMAS_DEVIRT_VCALL=1`：suite 全绿、difftest 0 不一致。
- `PYADAMAS_MIR=1`：suite 全绿（输出一致），但性能负收益（见 §5）。

## 1. devirt：静态接收者类特化（默认关）

- `src/opt/devirt.cpp` 新增 B 规则：调用点接收者静态类 C 已知，且模块内 C 的所有子类在该槽实现一致 → VCall 改 CallDirect；保留 A 规则（槽全局唯一）兜底。
- 命中（静态模拟，tests/run）：VCall 449 点，A 260（57.9%）+ B 新增 154（34.3%）= **92.2%**。
- 负结论：bench 执行收益≈0——A/B 命中都在构造包装（冷路径），`obj_dispatch.area()` 的槽 Shape/Rect/Square 三实现，静态不可直调。保持默认关。

## 2. P0 剩余三项

| 项 | 实现 | 验证 |
|---|---|---|
| 内建 getattr 取方法 | 运行期构造绑定方法值闭包（跳板读 %r10 环境，self 插回第 0 实参；float 包装器按 boxret/argbox/ret_f64 适配） | `dynattr_method_value.py` 与 CPython 逐字节 |
| 动态调用 arity | 代码地址→形参表 + resolve 兜底按 argc 比对，不符抛 TypeError | `dynattr_arity.py` |
| 字段动态读类型 | offset 字高 8 位类型位：float 装箱/解盒、bool 取真值、int coerce 并释放旧 Big | `dynattr_field_types.py` |

默认模块不发射新元数据（构造性保证），默认 asm 逐字节不变。

## 3. R4：字符串/dict 快入口（`PYADAMAS_INLINE_STRDICT`，默认关）

- `rt_dict.c` 新增 6 个 `dict[str,标量]` 专用入口 + `pa_dict_bump_str`；`call_inst.cpp` 只替换 call 符号，编组不动。
- **wordfreq Ir 221.89M → 202.20M（−8.9%）**（callgrind，同 N）；默认路径不变。
- 设计说明：string hash 缓存（`PyAdamasStr.chash`）基线已有，本轮补的是 dict 快入口与 bump 融合。

## 4. R2：list 访问内联的复核（重要修正）

- 实测：`pa_list_get/set` **自 0.287–0.303 起已默认内联**，动态调用数为 0；asm 里静态 `call pa_list_*` 是越界/kind 的**慢路径边**。
- 本轮新增 `PYADAMAS_INLINE_LIST`（默认关）只合并了 `list[float]` set 的 kind 守卫：nbody Ir 8.719M → 8.569M（**−1.7%**）；其余形态无变化。
- 结论：`docs/arch/24-beating-go.md` 已勘误——容器侧剩余大头是**边界检查**（nbody `NO_BOUNDS=1` 上界 −19.6%、spectral −6.5%），R2 重定义为 R2b「任意系数仿射下标 + float kind4 守卫的边界消除」。

## 5. MIR/RA 首版（`PYADAMAS_MIR=1`，默认关）：正确但慢

- 新增 `src/backend/mir.{h,cpp}` + `mir_emit.cpp`：IR→MIR、块级活跃性 + 区间包络、线性扫描 RA、verify_mir/selftest；非支持子集指令走 Fallback（物化→旧 gen_inst→装回）。
- 修掉 lead 验收抓到的 3 类 bug：计划跨函数泄漏（生成器 resume 带上一函数计划）、原生发射 dst 未改（13 处，部分形态会静默错值）、`crosses_fallback` 漏判循环回边；另修 build_plan move 后使用空 vector。
- 正确性：`PYADAMAS_MIR=1` suite 全绿、nbody/spectral 输出与默认一致、tests/run 全量 asm 过 `/usr/bin/as`。
- **性能（首版判负）**：nbody Ir 8.72M → **12.43M（+42%）**、spectral 5.95M → **10.43M（+75%）**。原因：① Fallback 物化开销（入口函数 43–56% 指令走 fallback）；② MIR 路径未接后端向量化/块临时池/槽提升（spectral 默认有 SIMD）。
- 处置：保留为默认关的基础设施（设计见 [26-mir-design.md](26-mir-design.md)）；下一步 P-A2：Fallback 只物化真正跨调用者、接入向量化、RA 驱逐策略，再谈收益。

## 6. 数字与门槛

- `src` 216 cpp / 101470 行；`typecheck.h` 扇入 41/216；AsmGen 字段预算 59→60（有理由放宽，已同步 12 号文档）。
