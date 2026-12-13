# 172 — R73 结果：P0 17→13、M4 99.5%、模块链、编译提速 -12%、CI/回滚就绪（2026-12-13）

> R73 用户要求「多派一点」+ 子代理 high 思考强度；本轮 11 条轨并行（P0×2、模块链、覆盖×3、速度×2、测试守卫、CI、性能审计），全部合并。目标：把「切到自举版」从能切推进到可安全切。

## 0. 总闸门（master R73 末）

| 项 | R72 末 | **R73 末** |
|---|---|---|
| **T5** | PASS（13:57） | **PASS（12:03；20 闸门全绿）** |
| **M4**（pa -O2 asm 逐字节） | 99.1%（567/572） | **99.5%（569/572，+2）** |
| **M2 / canonical** | 100% / 572 | **100% / 572/572**（674,953 行） |
| **自举 P0 盲区** | 17 | **13（−4：修 11 + 新检出 7）** |
| **tests/run 语料** | 767 例（accepted 425） | **778 例（+11 P0 回归用例）；accepted 458 / IR 371 / asm 360** |
| **matrix（778）** | — | pa 可运行 **360（46.3%）**、拒绝 320、接受但链接失败 **98** |
| suite / difftest | 837 / 766 | **848 / 777（0 失败）**（新增用例） |
| **自举切换 verify（最终树）** | PASS（canonical 572、M4 567） | **PASS：canonical 572/572、M4 569/572、e2e 46/46、tests/run wrapper 775/778（-O0 自举 275 / -O2 自举 176，0 不一致）** |
| fixedpoint | PASS | **PASS**（P1==P2、stage2==stage3、行为等价） |

## 1. P0 正确性：17 → 13（净 −4）

**修复 11 例**：
- `r73-p0-contract`（5 例）：stage0 type_tags「源码含 isinstance 按需自动开」的优先级复刻 + 进程内交接（asm_parse/pc_irfast）；asm 侧补 P2 tag 变体（pa_repr_any_t/pa_print_any_repr_t/pa_any_iter_list_t/pa_any_dict_items/pa_any_type_is）、间接调用 ptag 数组 + `%rdx` 返回 tag、tags 档 const.none/bool 编码、unknown RC 堆判据；mixed（inline_dict）按最终可迭代类型重跑 for-target 退化。329/331/isinstance_dynamic/isinstance_neg_branch/inline_dict_smoke 全 MATCH，contract_mask 归零。
- `r73-p0-lowering`（6 例）：for 目标重绑定下显式标注/形参类型保持（Env.ann + FOR_HOLE_NAMES + for_target 三处 pin）、空 list 全局 append 证据冲突保持 list[unknown]、`[nan,'x']` join 只允许 int↔float、模块级重复赋值按 stage0 hoist 收尾退化 unknown、容器判等链含 unknown 走逐元素 unknown 分派。562/188/list_mixed_numeric_eq/net_udp/487_append_list_rc/container_eq_nested_unknown 全 MATCH。

**新检出 7 例**（新增 11 个 P0 回归用例 + 更严口径后暴露，已入 `p0_guard` KNOWN 基线）：239_p3_minor / 261_is_none_msgs / 406_tuple_element_convert / 46_simd_reduce / optional_numeric_convert / class_decorator_name / list_self_ref_rc。

**守卫固化**：`tools/p0_guard.py`（三口径：stage0 基线 / wrapper 回退等价 / 自举直编 KNOWN）；`tools/checkall.sh` T4 自举改动时自动跑 p0-guard；gates 11/11 通过（-O0 与 -O2）。

## 2. M4：99.1% → 99.5%（+2）

- `r73-vec`：VECT 模板 C（`for_range_expr`：jvec 物化 + 2^m 除法移位 + 符号修正算术右移；SSE2 2-lane + AVX2 4-lane，AVX-512 段按 stage0 零字节拒绝但 label 基号照消耗）与模板 B（`list_nested_len`：原地 map + kind/affine/别名守卫 + int 乘三段重建）逐字节复刻，asm_o2_vec.py +541 行。
- 剩余 3 例：`augassign_subscript_nested`（模板 E，4–6h，跨步 scatter 判据族）、`for_enumerate`（模板 D，1.5–2.5h，VGuardProv 缓存）、`for_zip`（模板 F + RA caller-saved 族，M4 上界 570/572）。

## 3. 编译提速：L5 自编译 −12%（find_sub 去切片化）

- `asm_parse_meta.find_sub` 原实现每步 `s[i:i+n]` 切片（L5 一次自编译 **1.476 亿次临时切片**，analyze 相 ~7.5s）；改为首字符命中后逐字符比较（单字符驻留表、零分配）→ **analyze 11.0s→3.5s，端到端 59.09s→51.88s（−7.2s/−12.2%）**，产物逐字节不变（canonical/fixedpoint 全绿）。
- 剩余杠杆：frontend 7.6s 最大单项是 GC（~41%），analyze 残余 `asm_nn_window_bits` O(store.slot×块) 22M 次调用，emit 字符串拼接/malloc；lower 29–30s 占 ~60%。

## 4. 覆盖（多轨并行）：+33 例（分轨口径）

- `r73-cov-b13`（+11）：id()/int(str,base)/tuple()/repr+str(tuple)/sum 两参/type(x) 非异常/sorted 描述符('u'/递归 l·t)/hash()/any()/all()/isinstance(unknown)/min-max-abs(big)/format(big)。
- `r73-cov-m1`（+8）：用户类 print/repr、tuple repr、int(str,base)+格式化、dataclass 字面量默认值、complex 值面；新增段 lower_call_b/lower_decl_a/asm_main。
- `r73-cov-async`（+7）：生成器 return 值/raise/assert/无 finally try、任意位置 yield、throw()、协程堆返回值、asyncio 超时别名、挂起点 handler 快照（stage0 gen_suspend 移植）。
- 合并后实测：tests/run 778 例 accepted **458**、IR 逐字节 **371**、asm **360**（含 11 个新 P0 回归用例）。

## 5. 模块编译链（切默认的关键缺口之一）

- 新增 `asm_mod.py`（模块 init 包装器/`$ready`/`__pa_init` 序言 GC 根/类 `$vt$·$os$·$ms$` 导出）、`lower_modmode.py`（模块模式 lower）、`pc_mod.py`（入口 .s 符号闭包 → stdlib 56 条表+用户文件解析 → 递归模块发射 → as → 内容哈希缓存 → 链接）。
- R72 的 98 例链接失败中 **25 例** 转为「自举 build+run 与 stage0 逐字节一致」；72 例仍 rc=3 fail-closed（卡在模块源码本身的自举前端边界，非模块链）。canonical 572、fixedpoint 全绿。

## 6. 工程/CI/性能审计

- `tools/ci_selfhost.sh`（seed 构建→verify→matrix/fallback/bugs→阈值→artifact，113s PASS）+ `tools/selfhost_rollback_drill.sh`（四层回滚演练 13.7s、10 层 60 断言全 PASS）+ `.github/workflows/selfhost.yml`（advisory 非阻塞）+ release.yml seed artifact（均非阻塞；未在真 runner 实跑，已列未接项）。
- `tools/nightly_selfhost.sh`（R73 lead）：每夜自举 lane（seed 构建+切换验收+回退矩阵/P0 趋势，默认约 90s）；nightly_t5.sh 以 `NIGHTLY_SELFHOST=1` 可选接入（默认关，不改变现有 T5 时长）。
- `docs/arch/168` G3 性能审计：**G3 未达**——ungated 自举 -O2 中位 **1.49×**、最差 **4.15×**（nbody）；wrapper 当前交付面中位 1.01× 是 75% 回退的副产品；RA（fib/mandelbrot 1.23/1.69×）与 VECT（matmul 3.47×/nbody 4.17×/spectral 2.53×）是杠杆；seed -O2 有 nqueens SIGSEGV（硬门）。

## 7. 能力边界：现在能「安全切」吗

| 项 | 状态 |
|---|---|
| 切换通道（build/verify/enable/disable/install） | **PASS**（最终树 verify：canonical 572、M4 569、e2e 46/46、wrapper tests 775/778） |
| 回退兜底 | **PASS**（p0_guard 覆盖；wrapper 等价闸默认开；`PYADAMAS_NO_FALLBACK=1` fail-closed） |
| P0 盲区 | **13 例**（回退不触发；含 SIGSEGV/静默错值，已固化 KNOWN 守卫） |
| 覆盖 | 自举可运行 360/778（46.3%）；wrapper 全量 775/778 输出一致（57%+ 走回退） |
| 性能 G3 | **未达**（ungated 1.49× 中位；RA/VECT 需 R74–R75） |
| 结论 | **「可切、可回滚、可验收」达成；「默认翻」仍不通过**（G2/G3 + P0 13 + nqueens SIGSEGV 硬门） |

## 8. T5（终局验证）

| 闸门 | 结果 |
|---|---|
| suite / difftest | 848/0；777/0 |
| selfhost-ast / check | 773/773、911/911 |
| selfhost-canonical / e2e / io | 572/572（674,953 行）、36/0、10/0 |
| fixedpoint | PASS |
| netbench / win64 / bench-12x4 / cache_key / pin | 全 PASS；avx512/vect/perf SKIP |
| 总墙钟 | **12:03** |

## 9. 卫生治理

- 11 条轨全合并后删除分支/worktree；`git worktree list` 仅主树。
- 文档编号：168=perf audit、169=CI/rollback、170=p0 type_tags、171=modules、172=本轮结果。
- 合并期修复：cov-m1 的 lower_decl/lower_call/lower_import 续体切分与 manifest 段序、split 白名单 sha 重算、`selfhost_switch_verify` 的 canonical env 一致化（seed 与 stage0 参考统一 contract env，修 type_tags 按需开启后的 5 例假失败）。

## 10. 下一步（R74）

1. **P0 13 清零**（硬门）：139 classdeco 命名/类型、204 内联缓冲生命周期、263 临时栈记账、283 float 槽类型、506 with 异常 reraise、deep_nest 未知容器字面量、list_self_ref RC 等。
2. **RA 后端移植**（G3 第一杠杆，fib/mandelbrot → ~1.0，1–2 轨）。
3. **VECT 剩余 3 例**（模板 D/E/F；for_zip 还需 RA caller-saved）→ M4 570/572 上界。
4. 模块链剩余 72 例的模块源码前端能力（annotation Name(file)、base64/zlib/gzip CImport、statistics/itertools 扩展等）。
5. CI 真 runner 验证 + 默认切换 G1–G5 复核。

