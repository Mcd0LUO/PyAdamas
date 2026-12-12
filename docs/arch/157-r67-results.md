# 157 — R67 结果：M4 97.7%、覆盖 52.7%、modcache target 竞态修复、IR 交接测量（2026-12-13）

> R67 目标：继续 M4/覆盖，同时定位 R66 暴露的 T5 并发 flake、量化 IR 内存交接收益。4 条小轨并行，全部合并。

## 0. 总闸门（master R67 末，T5 全绿）

| 项 | R66 末 | **R67 末** |
|---|---|---|
| **M4**（pa -O2 asm 逐字节） | 97.2%（556/572） | **97.7%（559/572，+3）** |
| **M2** | 100% | **100%（572/572）** |
| **corpus accepted** | 394/767（51.4%） | **404/767（52.7%）**；IR 逐字节 326、asm 319 |
| **canonical** | 572/572 | **572/572**（674,961 行 asm） |
| **suite** | 836/0 | **837/0**（+cache:target 用例） |
| **difftest** | 766/0 | **766/0 不一致** |
| **自举 fixed-point** | PASS | **PASS**（T5 新鲜跑） |
| 结构预算 | 280/280 | **280/280** |
| **T5** | PASS（11:32） | **PASS（11:04；20 闸门全绿）** |

## 1. M4：97.2% → 97.7%（+3，零新增失配）

| 修复 | 根因 | 转绿 |
|---|---|---|
| inline 追加槽 owned 交接 | C++ `opt/inline.cpp inline_at` 把 `callee.slot_owned/unknown` 随槽拷进调用方（IR 不可见）；新增 `asm_o2a` 交接池（INL_EXT_OWNED/UNK，reset/add/owned），`opt_inline.inl_at` 映射槽时登记，`asm_o2.o2_frame_owned_overrides` 尾接读取 | param_reassign_swap、str_cmp_lt_basic |
| index 慢路径 fpslot 边界 | stage0 `gen_index_load` 的 list/tuple 慢路径（call pa_list_get）本就不发 spill/reload（str 下标慢路径才发）；新增 `fpslot_patch_skip` 判据 | capture_float |

剩余 13 例：向量化 7（整套 vect* 移植量级过大，维持负结论）、`builtin_minmax`/`unk_dyn_call`/`gen_yield_none`/`for_iter_local_counter`（stage0 `slot_unknown`/`vreg_ty` 幽灵 vreg 是进程内元数据、IR dump 不可见——按函数交接 lower 期元数据的方案留给 R68）、calls_div_args/for_range_expr（nn 元数据交接）。

## 2. P0/工程质量：modcache target 竞态（R66 flake 根因）

- **根因**：`build --target=win64` 与宿主构建共享同一 modcache 条目目录（旧目录键不含 target）。win64 COFF `mod.o`（`temp_stack` 非 TLS）覆盖宿主 ELF `mod.o`（`%fs` TLS）→ 并发时链接报 `TLS definition ... mismatches non-TLS reference`（163）或按错 ABI 执行段错误（csv_quoting 空输出/1 行输出）。manifest target 校验是事后校验，覆盖发生在「校验通过后、链接前」。
- **修复**：`src/driver/build_cache.cpp` 目录键加 `-T<target_abi>`（`target_scoped_module_cache()`，默认开，`PYADAMAS_INC_TARGET=0` 回退），manifest 校验保留双保险；`tools/config_registry.def` 登记；`tests/modcache_target.sh`（确定性+压力）+ `tests/run_tests.sh` 新增 `cache:target` 用例。
- **验证**：修复前 `--stress 15` → 60 次宿主构建 8 失败（13.3%）；修复后 `--stress 40` → 160 宿主×40 win64 **0 失败**；并发 3 轮（suite16 + difftest8 + win64 同跑）全绿；suite 837/0、difftest 766/0、cache_key_test 139/0。
- **遗留（R68）**：目录键仍未含 `-O` 级别与程序级 codegen 标志（opt/fastmath/ra_opt/.../type_tags/lang_gaps/deps），仍只在 manifest 事后校验；T5 中 difftest（-O0/-O2）与 suite 同目录写存在同类窗口（本轮未复现），建议折进目录键或延迟定稿缓存路径。

## 3. 覆盖：51.4% → 52.7%（+10）

B02 注解形态桶（8 例 B02 + 跨桶 2 例）：`sup_ty_extra`（显式 unknown/range[T] 进签名面）、`ann_sub_extra`（deque[int]/Deque[str]→collections.deque 擦除）、coerce str→big（pa_big_from_str）、显式 list[object]/list[Any] 空字面量不再被 append 证据细化、unknown 一元负（pa_any_neg）、裸 list[unknown] typed literal 的 float CPYFLOAT 装盒。

- +10：196_guarded_vcall、240_str_leaf_gc、246_unknown_rc_re_empty、262_unknown_call_own、263_p3_call_tag、401_big_dynamic_keys、ann_deque_generic、ann_range、list_sort_key、sort_key_str_method；其中 ann_range/240 为 **IR+asm 双逐字节**，其余 8 例 accepted 但 IR 不逐字节（RC 记账/推断/排序口径旧债，已登记 risk 名单——**覆盖面扩大但质量债同步 +8**，R68 质量债轨处理）。
- 负结论：B02 剩余 32 例首错已归类——联合类型值域 7、unknown 值面 ~10、生成器签名+yield 4、dict[float] 键 2、big 动态域 3（需 asm 侧注册 pa_any_to_big / key_kind=9）、其它单例（buffer/Decimal/裸 unknown）。

## 4. 编译吞吐：IR 内存交接测量（156 号文档）

- **关键负结论**：docs/127 §4.1「IR 重解析占 30–40% 内部时间」是 R58 旧 `parse_ir` 口径（57.3%/28.4s）；**R59 pc_irfast + R66 微优化后，L5 自编译 irparse 仅 2.73s = 4.6% 内部 / 4.3% wall**。
- 拆解：dump_ir 744.8ms、irwrite 26.4ms、irparse 2730ms（逐指令解析 ~1720ms）→ 文本往返可测上界 **3.50s（5.5% wall）**。572 语料级：wall 11,596ms，进程开销 57.8%，lower 43.0%、emit 17.8%、frontend 14.6%、irparse 10.7% 内部。
- **R68 建议**：B 路线（保留文本契约，默认内存交接）**1.2–1.7s（1.8–2.7% wall）**、0.5–1 人日、风险低；A 路线（结构化发射）2.6–3.9s、1.5–2.5 人日、高风险（88 发射点/40+ e_* 助手，lower_ir.py 已 1197/1200 行需拆段）。
- 负结论：语料级 B 只省 167–279ms（1.4–2.4% wall），不为 harness 做；-O2/M3 链不适用内存交接（opt_apply 在 IR 文本域）。

## 5. T5（终局验证）

| 闸门 | 结果 |
|---|---|
| suite / difftest | **837 ran ok / 0 失败；766 例 0 不一致**（flake 修复后 T5 并发下无复现） |
| selfhost-ast / check | 762/762、900/900（100%） |
| selfhost-canonical / e2e / io | 572/572（674,961 行）、36/0、10/0 |
| **fixedpoint** | **PASS**（P1==P2、stage2==stage3、行为等价 46/48） |
| netbench（串行独占） | PASS |
| win64 / bench-12x4 / cache_key / pin | 全 PASS；avx512/vect/perf 因本机 perf 不可用 SKIP |
| 总墙钟 | **11:04**（5 lane 并行 + netbench 串行） |

## 6. 卫生治理

- 4 条轨全合并后删除分支；`git worktree list` 仅主树；无外部遗留 worktree。
- nightly_t5.sh 全量实跑验证（R66 脚本）：334s 完成、失败正确留证到 `build/nightly/run-*/failure/`——正是本轮 flake 的发现渠道。

## 7. 下一步（R68）

1. M4 剩余 13：slot_unknown/vreg_ty 进程内元数据交接（4 例）+ nn 元数据（2 例）→ 98%+；向量化单列预算评估。
2. 质量债：R67 新增 8 例 accepted IR 差（RC/推断/排序口径）+ 既有 65→? 例，按族清零（IR 逐字节才是硬指标）。
3. 吞吐：IR 内存交接 B 路线施工（1.2–1.7s，低风险）；modcache 目录键补 opt 等维度。
4. 覆盖：B02 剩余 32 例中排联合类型/unknown 值面；或转 B05 类继承（16 例 ev 16/16）。
5. 工程：nightly 定时任务启用待人工批准；seed/CI 草案。

