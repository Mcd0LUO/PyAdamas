# 158 — R68 结果：M4 98.4%、IR 交接 B 路线落地、IR 质量债 +5、B05 多继承（2026-12-13）

> R68 目标：M4 元数据交接收尾、IR 内存交接 B 路线施工、IR 逐字节质量债、B05 类继承覆盖。4 条轨全部合并。

## 0. 总闸门（master R68 末，T5 回填）

| 项 | R67 末 | **R68 末** |
|---|---|---|
| **M4**（pa -O2 asm 逐字节） | 97.7%（559/572） | **98.4%（563/572，+4）** |
| **M2** | 100% | **100%（572/572）** |
| **corpus accepted** | 404/767（52.7%） | **406/767（52.9%）**；IR 逐字节 **332**（+6）、asm **323**（+4） |
| **canonical** | 572/572 | **572/572**（默认路径与 `PYADAMAS_IR_HANDOFF=1` 两态均 572/572，674,961 行） |
| **suite** | 837/0 | **837/0** |
| **difftest** | 766/0 | **766/0** |
| **自举 fixed-point** | PASS | **PASS**（默认路径；handoff=1 形态轨内亦 PASS） |
| 结构预算 | 280/280 | **280/280** |
| **T5** | PASS（11:04） | **PASS（11:24；20 闸门全绿）** |

## 1. M4：97.7% → 98.4%（+4，零新增失配）

| 修复 | 机制 | 转绿 |
|---|---|---|
| slot_unknown 历史位交接 | `lower_base_a` 新增 SLUNK 池（含 stage0 `store_slot` 的 unknown→已知类型升级历史位；全语料仅 4 槽，来源=for-gen 目标/用户类迭代目标）→ `asm_o2a.o2_base_frame_entries` 按 stage0 `build_frame_scan_info` 判据重建 → `asm_analysis` 帧推导消费；inline 追加槽走 `inl_ext_unk` 尾接 + `opt_inline.inl_unk_fix` 精确覆盖 | for_iter_local_counter、gen_yield_none |
| vreg maybe-pointer 交接 | `lower_base_a` 新增 VMP 池（每函数基础 vreg 的 `maybe_pointer(vtypes)`，覆盖定义指令被 -O2 删掉的幽灵 vreg）→ `opt_inline` 按 C++ 拷贝 `callee.vreg_ty` 稀疏登记 → `asm_analysis` scan_mask 尾接 | builtin_minmax、unk_dyn_call |

剩余 **9 例**：8 例向量化族（`for_range_expr` 首差即 VECT generic loop）+ `calls_div_args`（nn 元数据，stage0 vreg_nonneg 由 lower/inline 期决定，pa 从最终 IR 重算不同源）。

## 2. IR 内存交接 B 路线（编译吞吐，默认关待翻）

- 实现：`lower_mod2` 尾存 `LOWER_IRMOD_POOL`（替旧值，batch 不泄漏）+ `lower_irmod_pool()/lower_handoff_set()`；`pc_irfast.irf_from_lower(IrMod)->Module` 13 字段映射 + dump_ir 的 note 判据逐条复刻；`compile_canonical` 交接开关（`PYADAMAS_IR_HANDOFF`，默认 0）+ `.ir` 落盘开关（`CANON_IR_TEXT`，默认 1）。交接生效 = 快路径 + 交接开 + 无 `--opt`（文本优化管线需要文本，M3 不受影响）。
- **L5 自编译 A/B（同窗口）**：A0 基线 62.2s → A1（交接+`.ir` 落盘）**-4.2s（-6.77%）**、A2（交接+不落 `.ir`，生产形态）**-3.6s（-5.81%）**；产物 `.s/.ir` md5 逐字节全等。相级：irparse -0.72s、lower 省 dump_ir -1.14s → 物理收益 ≈ **1.5–1.75s**，与 156 号预测 1.2–1.7s 一致。
- 572 asm 语料（batch 单进程）：A2 -120ms（-5.3%），572 例 `.s` 聚合 md5 全等（无状态泄漏）；**语料级收益小，不建议为 harness 开交接**。
- 正确性：canonical 572/572 两态、fixedpoint PASS 两态（交接开形态 P1==P2 + stage2==stage3 + 行为等价 8/8）、`--opt=fold` 两态 md5 全等、静态判据 `pc_irfast_check --from-lower` 585/592 两路 Module 全字段相等（7 例 CPython 语义差异单列）。
- **决策**：本轮保持默认关（T5 走默认路径），R69 结合 T5/夜间稳定性翻默认 + 更新文档；如需保守，`.ir` 仍落盘的 A1 形态收益同样 -6.77%。

## 3. IR 逐字节质量债：+5 IR / +3 asm（accepted 零回退）

| 修复 | 转绿 |
|---|---|
| typed list literal 的 unknown 源 retain 走注册表（`pa_rc_inc_unknown`，按 coerce 后 vreg 类型而非目标元素类型） | 196_guarded_vcall（IR+asm） |
| `sorted(key=..., reverse=True)` 用 `~kind` 负数编码降序，不再排后 `pa_list_reverse` | 230_tuple_sort、sorted_key_abs（IR+asm）、sort_key_str_method（IR） |
| lambda 合成函数序言/入口 mark 的行注记（函数定义行） | 同上 |
| `bytes + bytes` 走通用 Bin（bin.add），不是 `pa_bytes_concat`（后者是 `+=` 形态） | 255_gzip_roundtrip（IR） |

负结论：246/263 属 typecheck 推断根轨；401 需 `needs_dynamic_big` 模块级标志 + dict 未知键写路径口径；262 函数值直调判定；ann_deque_generic 需类型模型级改动；list_sort_key 剩余 unknown 下标值面需 asm 侧注册 `pa_any_index`（已回退避免 accepted 下降）。

## 4. B05 类继承：多继承墙打通（+2 accepted，8 例越过 multiple inheritance 墙）

- 新增 `lower_inherit.py`（334 行）：MRO 线性化、布局基类 = MRO 首个有字段基类、非布局基类字段块、字段移位护栏、vtable MRO 合并、sealed 更新；`lower_expr` 切出 dataclass 展开段（1200→1048 行）；asm 类元数据 mro 取 lower MRO、继承槽祖先判据按 MRO 表。
- 结果：devirt_guard **accept + IR + asm 全链逐字节**（B05 首个真·多继承全链绿例）；37_mi_classbody accept（运行与 stage0 逐字节一致，IR 差=类体语句全局/字符串池提升时序，登记质量债 +1）；人工 MI 验证（菱形/mixin 在前）与 stage0 逐字节一致。
- 剩余 B05 14 例均需成套能力：`super.vcall` 全链 3、adjustor thunk + 字段 delta 2、绑定方法闭包 shim 1、stdlib 模块类跨模块继承 8（≥半天量级）。

## 5. T5（终局验证）

| 闸门 | 结果 |
|---|---|
| suite / difftest | **837 ran ok / 0 失败；766 例 0 不一致** |
| selfhost-ast / check | 762/762、900/900（100%） |
| selfhost-canonical / e2e / io | 572/572（674,961 行）、36/0、10/0 |
| **fixedpoint** | **PASS**（P1==P2、stage2==stage3、行为等价 46/48） |
| netbench（串行独占） | PASS |
| win64 / bench-12x4 / cache_key / pin | 全 PASS；avx512/vect/perf 因本机 perf 不可用 SKIP |
| 总墙钟 | **11:24**（5 lane 并行 + netbench 串行） |

## 6. 卫生治理

- 4 条轨全合并后删除分支；`git worktree list` 仅主树。
- IR 交接开关默认关、文档/工具（`ir_handoff_probe.py`、`pc_irfast_check.py --from-lower`）已入库，R69 翻默认前可直接 A/B。

## 7. 下一步（R69）

1. **向量化族评估**：8 例首差为 VECT generic loop（SSE2 2-lane map/reduction）；先做最小子集（单循环 map/reduction 形态）预算评估，决定是否投入。
2. **IR 交接翻默认**：结合夜间/T5 稳定性，把 `PYADAMAS_IR_HANDOFF=1`+`CANON_IR_TEXT=0` 翻为生产默认，更新 156/文档与缓存键；同步 `checkall` pa_compiler 缓存产物清单。
3. **质量债**：IR 332→继续清零（typecheck 推断根轨 246/263、dict big 键 401、asm 侧 pa_any_index 注册）。
4. **覆盖**：B02 剩余 32（联合类型/unknown 值面）或 B06 类体特性；目标 54%+。
5. **工程化**：nightly 定时任务启用待人工批准；seed/CI 草案。

