# 163 — R71 结果：运行期 P0–P3 审计修复合入、lower 查找缓存（-10%）、联合/类对象质量债、切换就绪度（2026-12-13）

> R71 目标：M4/覆盖收尾、lower 相编译提速、自举切换就绪度评估；同时合入外部交付的**运行期审计 P0–P3 修复批次**（推荐补丁，基于 d555bfe3 适配）。

## 0. 总闸门（master R71 末）

| 项 | R70 末 | **R71 末** |
|---|---|---|
| **T5** | PASS（12:18） | **PASS（11:58；20 闸门全绿）** |
| **suite / difftest** | 837/0 / 766/0 | **837/0 / 766/0**（另：补丁树 **ASan 全量 837/0**） |
| **canonical** | 572/572 | **572/572**（674,953 行；补丁后 stage0 -O0 口径） |
| **自举 fixed-point** | PASS | **PASS** |
| **corpus accepted / IR / asm** | 423 / 346 / 340 | **425 / 351 / 344** |
| **M2**（pa pipe IR == stage0 -O2 IR） | 100% | **100%（572/572）** |
| **M4**（pa -O2 asm == stage0 -O2 asm） | 99.1%（567/572） | **48.6%（278/572）⚠ 补丁后回退**（见 §4） |
| win64 / netbench / bench-12x4 / pin | PASS | **PASS** |

## 1. 运行期审计 P0–P3 修复批次（外部交付，已合入）

- 补丁：`build/runtime-p0-p3-fa726d35/runtime-p0-p3-r71.patch`（sha256 `8efc6ced…`，62 文件 +1253/−336；作者验收报告与证据归档在同目录 `validation.md` + `validation-evidence.tar.gz`）。
- 内容：析构复活与容器清空重入、跨类型数值容器与大整数键、异步首错/取消清理、嵌套 finally 保护区、显式异常原因与参数、内联异常叶帧、生成器完成值与首次 send、UTF-8 文本/正则位置、格式化与迭代器参数、宽回调栈传参；另删冗余后端调试字段（见 §4）。
- 本树验证（合入前在干净 worktree 验证，合入后 master 复验）：`check_size` PASS、split PASS、suite **837/0**、**ASan 全量 837/0**、difftest **766/0**、canonical **572/572**、fixedpoint **PASS**（5,523,431 行）、corpus 不变（425/351/344）、T5 **PASS 11:58**（win64/netbench/bench-12x4/pin 全绿）。

## 2. lower 相编译提速（名字查找缓存）

- `lower_base/lower_base_a/lower_ir` 把 lower 期线性名字扫描改成「dict + 下标/内容校验」：`gfind/gadd`（全局表）、`intern_str`（串池）、`cls_find`（类表）、`is_exc_name`（异常名集合）、`vs`（`%N` 文本复用）、`Env.find`（作用域表，L5 自编译 625,390 调用 / 827.9M 次比较）。
- 同窗口 A/B（L5 自编译，A2 生产默认，min 轮）：**-6.1s（-9.4%）～-16.4s（-21.7%）**，产物 `.s` md5 逐字节相同；canonical 572/572、fixedpoint PASS。共享机噪声大（同输入旧二进制 65–80s 漂移），保守下界仍 >4.5%。
- 行限：`lower_base.py` 1200、`lower_ir.py` 1194 → 尾段移入相邻段，split/size 全绿。

## 3. 质量债与覆盖

- **联合族 IR/asm 逐字节 +5/+4**（narrow_walrus_isinstance / isinstance_neg_branch / 571_union_types / del_method）：联合形参入口 `load.slot` 取联合文本、`release_heap_slots` 联合域出口释放、`setup_globals` 显式联合全局声明归一 unknown、early-release-site 泄漏口径、`store_field` 的 retain_for_store 口径。
- **类对象值模型（+2 accepted）**：`type[C]` 值面（load 类值/`__name__`/print/str/repr/构造器调用/isinstance 类目标/issubclass MRO 折叠）、类装饰器 `gen_class_decos`（从下到上调用 + 隐藏全局回写）；`139_class_decorator`/`138_class_value` 转 accepted（IR-diff 待收敛）。
- 覆盖 **423→425/767（55.4%）**；IR 逐字节 **346→351**、asm **340→344**。

## 4. ⚠ M4 回退（99.1% → 48.6%）与 R72 恢复计划

- **现象**：补丁合入后 M4 从 567/572 降到 278/572（294 例失配）；M2 仍 100%、canonical -O0 仍 572/572、fixedpoint PASS → 说明 lower/IR 面一致，差异集中在 **-O2 asm 发射**。
- **根因（已定位）**：补丁给 stage0 后端加了「每条指令的调试来源 fi」（`Inst.debug_origin`）——内联后指令指向内联源函数；`set_loc` 去重条件从 `line` 改为 `(line, fi)`，因此同一行不同来源会**多出 `.LdbgN` 表项**，且 traceback 表引用 `.Lfnname<origin>`（内联源函数下标）而非当前函数下标。自举 asm 侧仍按旧口径（`set_loc(line)`、`.Lfnname<fi_>`）→ 大量用例逐字节失配（类别统计以 `.Ldbg`/`.Lfnname`/标签序号为主，另有 EH/gen/import 后端改动带来的少量真实差异）。
- **R72 计划**：① 进程内元数据交接（复用 R66/R68 模式）：lower/inline 期记录每指令 `debug_origin`（内联拷贝时随指令传播），asm_emit 的 set_loc 去重按 `(line, origin)`、`.Lfnname` 引用 origin；② 逐族核对 EH/gen/import 后端改动的自举对齐（codegen_eh/gen/import_native_iter/import_stdlib_coll 等）；③ 目标 M4 回到 99%+，必要时把 M4 判据改为「新 stage0 口径」并在文档注明。

## 5. 自举切换就绪度（162 号文档）

- `tools/selfhost_seed.sh`：C++ stage0 -O2 从 L5 拼合源生成自举 seed（固定命令/路径、清空继承 `PYADAMAS_*`、冷 cache、sha guard），`--verify` 实跑 PASS（P1==P2 5,475,319 行、stage2==stage3）；产物 `build/seed/{L5_full.py,seed,manifest.json,P1.s,P2.s,stage2,stage3}`。
- 结论：**hybrid bootstrap（C++ 只当种子）已可复现**；**用户默认二进制切换暂不翻**（覆盖 55.4%、seed 驱动仅 7 模式、12 基准性能门未过、发布/回滚通道未建）；下一阶段 Phase 1 双工具链（`PYADAMAS_BIN`/`PYADAMAS_SELFHOST`、nightly seed lane、seed 作为被测编译器、CLI wrapper）。
- 附：M2 全集口径复核发现 12 例不可测（stage0 `ir -O2` 拒绝 6 + pa `--opt` 不可解析 6），可测集 **560/560=100%**；M4 99.1% 不能外推生产性能等价（R61 G10 自举产物体积 +55.4%）。

## 6. 卫生治理

- 补丁在独立 worktree 验证后 no-ff 合入；合并后删除 worktree/分支；顺带清理了 2 个外部审计遗留的 detached worktree（`build/runtime-p03-r71-*`、`build/runtime-r70-p03`）。
- 所有验证统一 `TMPDIR=build/tmp`（磁盘卷），/tmp tmpfs 保持低水位。

## 7. 下一步（R72）

1. **M4 恢复（最高优先）**：`debug_origin` 进程内交接 + EH/gen/import 后端对齐 → 回到 99%+；否则最终自举的 asm 等价判据不成立。
2. 质量债：联合族剩余（231_float_dict/263 等）+ 新增类对象两例（139/138）IR 收敛。
3. 覆盖：B06 剩余 dynattr/bound method/classmethod 族（55.4%→57%）。
4. 工程：切換 Phase 1 双工具链（seed lane/CLI wrapper）；nightly 定时任务启用（需人工批准）。

