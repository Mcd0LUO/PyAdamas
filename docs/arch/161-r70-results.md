# 161 — R70 结果：M4 99.1%、覆盖 55.1%、IR 交接 A2 默认（-7.1%）、ptag ABI（2026-12-13）

> R70 目标：M4 廉价收尾、IR 交接生产形态 A2 翻默认、质量债、B06 覆盖。4 条轨合并；期间有一次会话重置导致首批代理丢失工作（已清理并重派）。

## 0. 总闸门（master R70 末，T5 回填）

| 项 | R69 末 | **R70 末** |
|---|---|---|
| **M4**（pa -O2 asm 逐字节） | 99.0%（566/572） | **99.1%（567/572，+1）** |
| **M2** | 100% | **100%（572/572）** |
| **corpus accepted** | 415/767（54.1%） | **423/767（55.1%，+8）**；IR 逐字节 **346**（+5）、asm **340**（+10） |
| **canonical** | 572/572 | **572/572**（674,961 行） |
| **suite** | 837/0 | **837/0** |
| **difftest** | 766/0 | **766/0** |
| **自举 fixed-point** | PASS | **PASS** |
| 结构预算 | 280/280 | **280/280** |
| **T5** | PASS（11:18） | **PASS（12:18；20 闸门全绿）** |

## 1. 编译吞吐：IR 交接生产默认 A2

- `CANON_IR_TEXT` 默认 1→0（canonical 不写 `<out>.ir`）；`PYADAMAS_IR_HANDOFF` 保持默认开；env 读取修成双向（`=0/1` 都认，否则翻转后 harness 的 `=1` 被忽略——本轮实测踩到并修正）。
- 23 个 `.ir` 消费者（canonical/corpus/prodbin/fixedpoint/各类 selfhost check 工具）显式 `CANON_IR_TEXT=1` 保契约；`.ir` 缺失时 rd 侧工具仅清理 stale 文件，不受影响。
- **L5 自编译同窗口 A/B**（min 轮，产物 `.s` md5 全等）：A0 回退 64.06s → **A2 默认 59.49s（-4.57s / -7.1%）**；A1（交接+`.ir`）65.0s（噪声内）。canonical 572/572、fixedpoint PASS（P1==P2 5,455,671 行）、prodbin all PASS、corpus 统计不变。
- 缓存键：pa_compiler 缓存键含拼合源码 sha；fixedpoint 指纹含 selfhost 全量源码 → 自动失效，无需新维度。

## 2. M4：99.0% → 99.1%（+1，零新增失配）

- **`calls_div_args`**：stage0 的 `vreg_nonneg` 由 lower/inline 期决定（内联/折叠新建 const vreg nn=0），pa 从最终 IR 重算不同源。仿 R68 SLUNK/VMP 新增 **NN 池**交接：`IrFn.vnn`（lower_ir.fn_def 按 stage0 nonneg_of 文本面规则填）→ `lower_base_a` NN 池 → `opt_inline` 随 vmap 拷贝（`inline.cpp:276` 口径）→ `asm_nn.py`（新增 201 行；文本重算窗口识别从 asm_analysis 移入）在 -O2 消费，-O0 零消费。
- 剩余 **5 例**全部是 VECT 模板 B–F（augassign_subscript_nested/for_enumerate/for_range_expr/for_zip/list_nested_len），首差整块 `# VECT generic loop`；`for_zip` 归因确认残余仅 caller-saved RA 2 处（未实现）。

## 3. 质量债与覆盖

**ptag ABI asm 路径（R69 定位项，完成）**：按 `src/backend/tag.cpp` 逐字复刻非 type_tags P3-1b ABI（双入口 gadget `xorl %r11d; jmp $pb / $pt:$pb`、序言 `emit_ptag_param_load`、直调 tag 数组 `leaq; call $pt`、unknown 返回 `%rdx` 带 tag 读回）→ **asm +6 例**：list_sort_key、stable_reverse_keys、sort_key_str_method、163_stdlib_typing、402_early_return_rc、262_unknown_call_own。
**262**：拆 ABI-ret/call-ret 两表（无 return 的无注解函数 ABI=unknown、调用点=None）→ IR+asm 双绿。
**覆盖 +8（B06 邻域，实际做的是 del/切片赋值）**：`del` 下标/切片删除（`pa_list_del_index`/`pa_list_slice_del`）、切片赋值（`pa_list_slice_assign`）；4 例 IR+asm 双逐字节（del_name/304_borrow/17_slice_assign/431_for_list_dynamic_len），其余 4 例 accepted IR-diff（类型推断旧债）。B06 类对象值模型（class object value/need_class_obj/dynattr）经评估需 150–300 行独立项，转 R71。

## 4. 负结论

- 联合族 narrow_walrus_isinstance/isinstance_neg_branch/571_union_types 距 IR 逐字节只差两处（出口 release 在 lower_ir.release_heap_slots、全局类型归一在 lower_mod2.setup_globals，本轮分工避开）→ 下一轨补齐即成对（预期 +3 IR+asm）。
- 231_float_dict 需 cmp_as_bits strip_optional（lower_ir）+ RC 差；263 仅 asm 结构改善 IR 仍差；M4 向量模板 B–F 8–12h 需单独立项。
- 会话重置导致首批 4 代理中 3 个丢失未提交工作（仅 A2 保住 1 个 commit）；已清理 4 个 worktree/分支并按新纪律（10–15 分钟必 commit）重派，恢复进度。

## 5. T5（终局验证）

| 闸门 | 结果 |
|---|---|
| suite / difftest | **837 ran ok / 0 失败；766 例 0 不一致** |
| selfhost-ast / check | 762/762、900/900（100%） |
| selfhost-canonical / e2e / io | 572/572（674,961 行）、36/0、10/0 |
| **fixedpoint** | **PASS**（P1==P2、stage2==stage3、行为等价 46/48） |
| netbench（串行独占） | PASS |
| win64 / bench-12x4 / cache_key / pin | 全 PASS；avx512/vect/perf 因本机 perf 不可用 SKIP |
| 总墙钟 | **12:18**（5 lane 并行 + netbench 串行；TMPDIR=build/tmp） |

## 6. 卫生治理

- 4 条轨全合并后删除分支；`git worktree list` 仅主树。
- nightly TMPDIR 防护（R70 首提交）生效：nightly 默认 `TMPDIR=build/tmp`；本轮所有验证也统一用磁盘卷 TMPDIR。

## 7. 下一步（R71）

1. 质量债：联合族 3 例（release_heap_slots + setup_globals 两处，预期 +3 IR+asm）→ IR 349+。
2. 覆盖：B06 类对象值模型（class object value 150–300 行，连带 138_class_value/classmethod_cls）+ B02 剩余；目标 57%+。
3. M4：VECT 模板 B–F 预算决策（单列 2–3 轨或明确冻结在 99.1%）；RA caller-saved for_zip 可选。
4. 吞吐：lower 热点（占 55%）的可测量化优化；nightly 定时任务启用（需人工批准）。

