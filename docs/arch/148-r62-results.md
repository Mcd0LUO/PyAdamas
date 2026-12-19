# 148 — R62 结果：M2 100%、M4 81.8%、覆盖 348/748（46.5%）、T5 PASS（2026-12-12）

> R62 一批 9 个并行子代理（M2/M4/覆盖/质量债），其中 cov-b02 被人工中止（未合并）；lead 合并其余 8 轨并终验。

## 0. 总闸门（master `791ae28b`，T5 全绿）

| 项 | R61 末 | **R62 末** |
|---|---|---|
| **M2**（pa pipe IR == stage0 -O2 IR） | 99.3%（568/572） | **100%（572/572）**；pipe fail-closed 0、`--opt-strict` rc=0 |
| **M4**（pa -O2 asm == stage0 -O2 asm） | 33.6%（192/572） | **81.8%（468/572）**（idx+devirt+layout+pin 合轨后实测） |
| **corpus accepted** | 315/748（42.1%） | **348/748（46.5%）**；IR 逐字节 296、asm 291（52 例 IR 差，多为新接受例的既有类型洞/记账债） |
| **canonical** | 572/572 | **572/572**（IR+asm 逐字节，674,736 行 asm） |
| stage2 fixed-point | PASS | **PASS**（P1==P2、stage2==stage3、行为等价 46/48） |
| **T5**（五 lane 并行） | PASS | **PASS**（全 20 闸门绿；装载高时墙钟 6:02，netbench 4:53 为异常耗时） |

## 1. M2：99.3% → 100%

- **r62-m2-borrow**：移植 `src/lower/borrow.cpp` 只读借用槽细化（新增 `lower_borrow.py` 872 行：PARAM 根候选/retain store 形状/出口 release 形状/CFG 可达性）+ `opt_inline` 补 `has_handlers` 门禁（exc_scope_matrix）→ M2 568→**572/572**，pipe fail-closed 0，canonical/corpus 零回归。
- 负结论：FRESHLOCAL/PRIVATE_GLOBAL/GLOBAL 根未移植（fail-closed）；572 语料内 C++ borrow 仅 3 例生效且全为 PARAM 根。

## 2. M4：33.6% → 81.8%（四个子轨）

| 子轨 | 内容 | 单独增量 |
|---|---|---|
| 下标内联（idx） | `asm_o2_idx.py`：checked index.get/set 的 -O2 内联（边界检查+data 直取 / kind+位图/旧值释放 / str 下标 pa_char_tab） | 198→260（+62） |
| devirt | `asm_o2_devirt.py`：`vcall_inline.cpp` 守卫直调 + 叶子整数方法内联 | 198→248（+50） |
| layout+pin | `asm_o2_layout.py`（`layout.cpp` 逐位复刻：CFG/支配/循环深度/频率/IR 序先验/Kuhn/破环/链拼接/对齐）+ `asm_o2_pin.py`（`param_pin.cpp` 形参入口寄存器直通） | 198→301（+103） |
| **合轨实测** | 四轨叠加（互不重叠的形态） | **468/572（81.8%）** |

- 新增工具 `tools/selfhost_o2_asm_match.py`（M4 逐例对拍，热态 ~1.4s，`--list/--diff/--json`）。
- 剩余 104 例首差族：devirt/布局混合 14、非 devirt 形态 40（append 内联 38 为下一最大项）、其余为浮点槽提升 22 / RA·cfi 11 / caller-saved 池 / 向量化 / 入口剥离 3 / M2 分母 4。
- 负结论：`vcall-add` 融合/多继承 thunk/tail 对齐/64B 热循环头对齐本语料 0 命中未做；pa 自身类型检查拒绝同名变量跨类型复用（新 selfhost 代码必须过 pa check，踩坑记录见 145）。

## 3. T-COV：315 → 348（+33）

| 轨 | 内容 | accepted 增量 |
|---|---|---|
| cov-b05 | 标准库/file-io：非 ASCII bytes 字面量原始字节 IR 池口径、for 文件对象/readlines、pathlib 元素迭代、变长 tuple、f-string Convert（新增 `lower_io.py`） | +12（10 例全逐字节） |
| cov-b18 | 隐式转换/运算族：coerce 全量对齐（数值域/Optional 剥壳/Path→str）、BoolOp join/装箱、AugAssign 槽加宽、模块级预扫 | +17（3 例全逐字节） |
| cov-vararg | 调用点 `bind_args`（关键字/默认值/*args/**kwargs/Starred 展开）+ `sorted(key=)` 键表 + asm func 形参括号配对 bug 修复 | +8（3 例 IR 逐字节） |
| cov-b02（中止） | Optional/typing/定宽整数/assert 降级（+13 自测）—— 被人工中止，**未合并** | — |

- 质量债（qdebt 轨）：`pa_dyn_check` 运行期检查发射（P0 正确性，修前 Any→list[类] 静默错值）、retain_elem、re.Pattern.sub 求值序 → 已知 IR 差 36→33（在 315 树上）；本轨后 accepted 增至 348，IR 差总数 52（新增例的既有债，见 138 归因）。

## 4. 工具/流程

- 闸门前置优化（R60/R61 延续）：micro 1.5s / smoke ~15s / merge 40-60s / T5 并行 5 lane（装载高时 3-6min）；本轮新增 `--no-fixedpoint`（中间合并跳过 2.5min）。
- **本轮教训**：9 个 40-60min 重任务同时派发 + lead 反复 wait_agent 空等；下轮改为每波 3-4 个小任务、完成即合、lead 等待期做验收/文档而非空转。

## 5. 下一步（R63）

1. **M4 收尾**：append 内联（38 例）+ 浮点槽提升（22）+ RA/cfi（11）+ caller-saved 池 → 默认口径 ≥90%。
2. **覆盖**：348→≥50%（374+）；B02 中止轨重派（Optional/typing/assert）+ B12 类方法默认值/vararg + subprocess 面。
3. **质量债**：52 例 IR 差按 138 Top5 清零（rc 记账 → 推断类型 → deque 元素类型）。
4. **M3 扩展**：full -O2 链 e2e/bench 全量（G10 剩余差距归因）。

