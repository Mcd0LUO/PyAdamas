# 130 — R57–R58 结果：M2 21.3%→74.9%、覆盖 163→199、自举闸门全绿（2026-12-12）

> R57/R58 两轮合并了 13 条并行轨（T-OPT ×5、T-COV ×6、T-PROD/T-SPEED ×2），外加 2 个 master 级阻塞修复。

## 0. 合并后总闸门（本轮末实测）

- canonical **494/494**（IR+asm 逐字节，含 417 旧例零回归）
- corpus accepted **199/748（26.6%）**，IR 逐字节 **197/199**、asm **194/199**（3 例已知旧账：306_borrow_exc 的 rc_dec_unknown 1 行、495_exception_semantics vreg 偏移、vect_stride_scatter；均为 borrow/vreg 编号面，非本轮回归）
- stage1 **6/6 ACCEPT**；stage2 fixed-point **PASS**（P1==P2 3,496,452 行、stage2==stage3、行为等价 16/16）
- strict 负例 parity **DANGER 0**、行为一致 **24/24（100%）**、首错文本 0/24（fail-closed 达标，文本未对齐）；check_size/split_check/docs links 全过
- 自举二进制：stage0 -O2 编 L5 可复现（两次构建 sha 相同），canonical 497/497

## 1. T-OPT（M2）：21.3% → 74.9%

| 轨 | 内容 | M2 贡献 |
|---|---|---|
| opt-rc1 | rc_redundant_pairs(#27) + rc_immortal_elide(#30) + STRBYTES 交接 | 21.3→42.0%（oracle r/m 455/455） |
| opt-rotate | rotate_loops #18/#26 两槽 | 42.0→44%（oracle 455/455） |
| opt-small | fold 全口径修复（291→455/455）+ self_unroll(#5) | →**74.9%（352/470）**，缺口 21→16 槽 |
| optpipe2 | setjmp/func.code IR 模型 + 幽灵 vreg 尺寸交接 + handler 口径 + forward_slot/global_loads(#8/#10/#19) | oracle 455/455；基础设施缺口归零 |

- 剩余 **11 个默认开槽**（#6 exc_direct、#9 unroll_const、#11/#12/#15 dict 融合、#14 promote_globals、#17 version_bounds、#28 parity_fuse、#29 rc_unknown、#32 list_data_ptr、#33 and_chain、#34 arg_hoist）+ 7 个门控默认关槽；施工计划见 `129-r58-m2-gap-reasoning.md`。

## 2. T-COV（覆盖）：163 → 199

| 轨 | 内容 | accepted |
|---|---|---|
| covmod | 重复/拼接/dict |/range/get-or/copy-range | +12（→145） |
| covunk | 裸 list 洞/list[unknown] 迭代/B17 数值面 | +7（→140；B16 13→5、B17 15→1） |
| covasync | 嵌套函数+堆闭包 cell（新 lower_closure.py） | +3；B09 12→0 |
| covinf | 缺注解推断窄子集（新 lower_infer.py） | +5；B01 上界实测 5 例（其余需 unknown 值域） |
| covstrict | strict 负例 parity（新 selfhost_strict_parity.py） | DANGER 6→0、parity 24/24 |
| covmisc1 | 原生模块类 datetime/pathlib/re.Pattern（新 lower_natcls.py） | +12（→186 全逐字节） |
| covmisc2 | B13 内建面 zip/min-max/type-attr/instance-call（新 lower_builtin2.py） | +6（canonical 489） |
| covexcept | 富异常：raise from/__cause__/args/富异常类实例/type(e).__name__ | +7（→199） |
| covasync2 | async/await 最小子集（gen.* 状态机+resume 堆帧 ABI，新 lower_async.py） | +1；B07 24→23 |

- 覆盖轨迹：133（R55）→163（R56）→**199（R58，26.6%）**；B05/B09/B16/B17 基本清空，剩余主桶：B07 async 23、B01 unknown 域 38、B08 生成器、B04 模块类余项。

## 3. T-PROD / T-SPEED

- **G8 L5 parity 工具**（`selfhost_l5_parity.py`）：L5 跨实现差异 100% 归因（lang_gaps 96%、dataclass repr/eq 4%、import 全局 2 个）；parity 不成立 → M4 门已定义。
- **`--emit-level=o0|o2` 契约**：o0 恒等、o2 fail-closed(rc=3) 不静默；13/13 契约自检。
- **吞吐剖析**：pa 编 L5 52.8s vs C++ -O2 5.45s（**9.7×**）；相分布 **IR 文本重解析 57.3%**、IR 生成 15%、asm 生成 13.9%；batch 单进程模式 canonical **1.83×**（3.29→1.80s）。
- 结论：M4 的硬风险不是产出正确性而是**编译吞吐**（IR 文本往返），需内存交接或批处理。

## 4. 本轮修复的 master 级阻塞

1. **L5 拼合 IndentationError**：prodspeed 把 pa_compiler 尾段切到 pc_tail.py 后，splicer 的 `cut_main` 只按单文件裁尾 → L5 拼合出孤儿 main 体；改为 `cut_main_join`（pc 组先拼再裁尾），fixedpoint/stage1 恢复。
2. **1200 行硬限二次切段**：pa_compiler→pc_tail、lower_base/asm_emit→后继段、lower_expr/lower_call/lower_mod 再切；全部纯文本搬移（拼接逐字节等价）。
3. **文档编号冲突**：122/123/126/127 多轨撞号，新增 129/130 归档；老编号保留（历史）。

## 5. 下一步（R59）

1. **M2 批 A**（#6 exc_direct、#28 parity_fuse、#29 rc_unknown_specialize）：纯推理施工计划已写（docs/arch/129），batch 内不跑单改动闸门，批次末统一验证。
2. **M2 批 B/C/D**：dict 融合 → unroll/promote/version_bounds → list_data_ptr/and_chain/arg_hoist。
3. **覆盖**：B07 async 余 23（asyncio 模块类/Task/Future）、B08 生成器/asyncgen、B01 unknown 域、B04 模块类余项。
4. **吞吐**：IR 文本往返（57%）→ 内存交接/批处理，目标 pa 编 L5 < 20s。
5. **M3/M4 就绪项**：L5 parity（G8）逐族修复、-O2 档产物契约、生产管线的编译吞吐。
