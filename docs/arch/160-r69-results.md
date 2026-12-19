# 160 — R69 结果：M4 99.0%、覆盖 54.1%、IR 交接翻默认、VECT 模板 A、tmpfs 事故（2026-12-13）

> R69 目标：M4 向量化预算与最小落地、IR 内存交接翻默认、IR 质量债、B02 联合/unknown 覆盖。4 条轨合并；另有 /tmp tmpfs 写满事故的定位与恢复。

## 0. 总闸门（master R69 末，T5 回填）

| 项 | R68 末 | **R69 末** |
|---|---|---|
| **M4**（pa -O2 asm 逐字节） | 98.4%（563/572） | **99.0%（566/572，+3）** |
| **M2** | 100% | **100%（572/572）** |
| **corpus accepted** | 406/767（52.9%） | **415/767（54.1%，+9）**；IR 逐字节 **341**（+9）、asm **330**（+7） |
| **canonical** | 572/572 | **572/572**（默认 A1 交接路径与回退两态均 572/572，674,961 行） |
| **suite** | 837/0 | **837/0** |
| **difftest** | 766/0 | **766/0** |
| **自举 fixed-point** | PASS | **PASS** |
| 结构预算 | 280/280 | **280/280** |
| **T5** | PASS（11:24） | **PASS（11:18；20 闸门全绿，TMPDIR=build/tmp 磁盘卷）** |

## 1. M4：98.4% → 99.0%（+3，零新增失配）

- **VECT 模板 A 最小子集**（新增 `asm_o2_vec.py` 325 行）：stage0 `# VECT generic loop` 的「无内存访问 int 归约」形态（SSE2 2-lane + AVX2 unroll4 + AVX-512 派发三段；j/acc 寄存器、n 操作数（reg/imm/mem）、不变量来源、9 个 label 基号逐位复刻），判据为 stage0 `try_loop` 接受条件的**严格子集** → 只可能少翻绿不会误发。转绿 `global_stmt`、`while_nested`、`for_list_nested`；-O0 canonical 674,961 行零变化；fixedpoint PASS。
- **预算评估（159 号文档）**：`PYADAMAS_VECT=0` 归因显示 8 例失配中 7 例 VECT 是唯一首差族（`for_zip` 另叠 RA caller-saved 差，`calls_div_args` 属 nn 元数据）；全族移植上界 = 570/572（99.65%）。`vect*.cpp` 7,255 行/24 文件，最小完整子集也需 ≈2,300 行判据；8 例向量块中 3 例同构模板 A 已落地。剩余模板 B–F（list_nested_len/for_range_expr/for_enumerate/augassign_subscript_nested/for_zip）合计 **8–12h ≈ 2–3 个 R70 轨，不建议常规排入**；便宜先做 `calls_div_args`（nn 元数据，1–2h）+ `for_zip` 的 RA caller-saved 族。

## 2. IR 内存交接翻默认（A1 生产路径）

- `IRHANDOFF_ON` 默认 0→1（`PYADAMAS_IR_HANDOFF=0` 回退），`.ir` 仍落盘（`CANON_IR_TEXT` 默认 1，保 canonical/fixedpoint/prodbin 契约）；canonical/fixedpoint/suite/prodbin/corpus 全绿，产物逐字节不变，固定点 P1==P2 5,373,341 行。
- 相级收益：irparse **-0.59s/57s**（A1）；**口径修正**：R68 预期的 -1.2~-1.7s 对应 A2（`CANON_IR_TEXT=0` 不落 `.ir`），A2 需 harness 显式付 `.ir` 契约，本轮保持 opt-in（文档 156 §4.4.1 已修正）。缓存键无需改（pa_compiler 缓存键含拼合源码 sha；fixedpoint 指纹含 selfhost 全量）。

## 3. 质量债与覆盖

**IR 逐字节 +7（339）、asm +5（328）**（qdebt2，accepted 零回退）：
- `devirt_module` 移植（Global/FuncAddr 路径）、`dynbig_scan/hash_key_kind_of/retain_dict_elem`、dict 未知键写 retain_elem 注册表口径、`pa_any_index` 注册进 GENERIC_RTS、vararg_slots/PROG_FLAGS。
- 转绿 7 例：401_big_dynamic_keys、329_type_tags_repr、dynamic_print_values、star_args_forward、zip_star_unpack（IR+asm）；list_sort_key、stable_reverse_keys（IR）。负结论：list_sort_key/stable_reverse_keys 的 asm 差唯一根因 = pa 未复刻 stage0 0.328 非 type_tags ptag ABI（另轨）；262 需拆 ABI-ret/call-ret；246/263 属 typecheck 推断根轨。

**覆盖 406→415（54.1%）**（B02 union/unknown）：联合类型签名面（`A | B` join 口径、unknown 注解名解码）、联合域按 unknown 装箱/RC/print、isinstance 静态折叠+运行期探针（str/seq/dict/complex/float/int/bool/bytes/类）、isinstance 流敏感窄化、walrus 表达式、unknown 接收者动态属性读 `pa_dyn_get_attr`、dict[float,K] 键放宽。+9 例（192_dict_cache/231_float_dict/279_gc_incr_midwrite/571_union_types/inline_dict_smoke/isinstance_dynamic/isinstance_neg_branch/narrow_walrus_isinstance/unknown_subscript），**均为 accepted-but-IR-diff（质量债 +9）**，accepted 零回退。

## 4. ⚠ 事故与恢复：/tmp tmpfs 写满

- 现象：T5 中 `suite`/`M2`/`bench-12x4`/`win64_target` 等出现链接失败 `ld: final link failed: No space left on device`；一度被误判为 modcache 竞态。
- 根因：`/tmp` 是 **36G tmpfs**，历史多轮/多轨的 splice 产物、probe 目录、prodbin/optpipe 临时件累积到 29G；T5 并发写入触发 ENOSPC。清理 19G 陈旧临时目录后恢复（df 27G free），L5 构建/ M2/T5 正常。
- 防护：本轮 T5 起用 `TMPDIR=$PWD/build/tmp`（磁盘卷）；并修了一个测试卫生 bug：`path_dynamic_receiver.py` 硬编码 `/tmp/./r22_probe` 对照路径，`mkdtemp` 未固定 dir 导致外部 TMPDIR 改变排序期望（T5 假失败）→ 改为 `mkdtemp(dir="/tmp")`。**建议 nightly/CI 固定 `TMPDIR` 到磁盘卷 + 定期清 `/tmp`**。

## 5. T5（终局验证）

| 闸门 | 结果 |
|---|---|
| suite / difftest | **837 ran ok / 0 失败；766 例 0 不一致** |
| selfhost-ast / check | 762/762、900/900（100%） |
| selfhost-canonical / e2e / io | 572/572（674,961 行）、36/0、10/0 |
| **fixedpoint** | **PASS**（P1==P2、stage2==stage3、行为等价 46/48） |
| netbench（串行独占） | PASS |
| win64 / bench-12x4 / cache_key / pin | 全 PASS；avx512/vect/perf 因本机 perf 不可用 SKIP |
| 总墙钟 | **11:18**（5 lane 并行 + netbench 串行） |

## 6. 卫生治理

- 4 条轨全合并后删除分支；`git worktree list` 仅主树；/tmp 清理后 27G 可用。
- 归档目录仍保留 `/tmp/archive-r65-worktrees/`（412K）。

## 7. 下一步（R70）

1. M4 廉价收尾：`calls_div_args` nn 元数据交接（1–2h）→ 99.2%；`for_zip` 的 RA caller-saved（4–6h 可选）。
2. 质量债：IR 341→+5（ptag ABI asm 路径 = 2 例 asm；262 ABI-ret/call-ret 拆分；typecheck 推断根轨）。
3. 覆盖：B02 剩余（生成器签名 4、Decimal/buffer）+ B06 类体/类对象；目标 56%+。
4. 吞吐：评估 A2 默认（harness 显式 `.ir`）与 lower 热点。
5. 工程化：nightly/CI 固定 TMPDIR 到磁盘卷 + 定期清 /tmp；定时任务启用（需人工批准）。

