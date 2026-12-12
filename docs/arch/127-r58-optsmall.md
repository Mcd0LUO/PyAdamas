# 127 — R58 T-OPT：fold 口径补齐 + self_unroll 移植（2026-12-12）

> 轨道：自举替换 C++ 战役（[124](124-selfhost-replace-cpp-plan.md)）**T-OPT / M2 主线**。
> 基线 master `3f728e7c`，**已 rebase 到 master `2d96a8f4`（canonical 470，2026-12-12）**；分支 `p427-opt-small`；
> worktree `/src/luo-proj/.wt/p427-opt-small`。§0/§2/§3 的单 pass oracle 与 M2 归因数字是在 base-455
> 用例集上测的（rc/rotate 轨并入 master 前），rebase 后的合并口径见 §5。
> 改动面：只改 `selfhost/` + `tools/` + 本文档（无 C++/runtime 改动）。stage0 = `build/lead/pyadamas` 只读。

## 0. 结论摘要（本机实跑 2026-12-12；canonical 455 例，base `3f728e7c` 用例集）

| 项 | R57 末 | 本轮（R58） |
|---|---|---|
| **fold 单 pass oracle**（C++ `fold_all`，非 opt_stats 槽） | 未验；291/455 逐字节（164 例差） | **455/455 逐字节** |
| **self_unroll 单 pass oracle**（C++ `fold→inline链→self_unroll`） | 未移植 | **450/455 逐字节**；5 例为 inline 层既有差（闭包 `env_slot` 文本不可见，见 §4） |
| **M2 进度**（pa `--opt=pipe` == stage0 `ir -O2`） | 97/455（21.3%），缺口 21 槽 | **147/455（32.3%）**，缺口 **20 槽**；无损失例 |
| 归因 | — | fold 口径 +47 例；self_unroll +3 例（rc/rotate 等缺槽仍是主阻断） |
| **rebase 后**（master `2d96a8f4`，含 rc/rotate，canonical 470） | R57c 191/455（42.0%） | **352/470（74.9%）**、缺口 **16 槽**、pipe fail-closed 0（详见 §5；fold 口径是最大叠加放大项） |
| 零回归（默认路径） | 455/455 | **455/455 IR + 455/455 asm**（run-ok 455） |
| 语义 A/B（优化产物 stdout+rc == 未优化） | 94/94 | **94/94**（链接跳过 2：stdlib_pymod extern） |
| 硬闸门 | — | canonical 455/455；stage1 **6/6 ACCEPT**（L5 canonical 455/455）；fixedpoint **P1==P2**；check_size / split_check 全过 |
| `--opt-level=2 --opt-strict` | fail-closed | fail-closed（rc=2，缺槽 20） |

## 1. 选型依据（命中面，只读探针）

`PYADAMAS_OPT_STATS=1 build/lead/pyadamas ir -O2 <case>` 扫 canonical 455，按「C++ PASS-ORDER 中
pa 尚未覆盖、且 C++ 侧 changed 的槽」排序（排除 rc 与 rotate 两轨）：`self_unroll` #5=32 例首差、
`promote_globals_in_loops` #14=14、`arg_hoist` #34=7、`cse#1` #20=6、`unroll_const_loops` #9=3。
但先量了更底层的一件事：**pa fold 与 C++ `fold_all` 单 pass 有 164/455 例差**（R57 文档 §5.4 的
待复核项）——fold 是 head/tail 隐含首尾遍，任何 fold 差都会让后续所有槽的输入 IR 变形，先补它收益最大。

## 2. fold 口径补齐（`selfhost/opt_fold.py`，C++ `src/opt/opt.cpp` fold_all + `fold.cpp`）

R44/R45 迁移时有意省略的项全部按 C++ 补上，逐条对应：

| 子变换 | C++ 口径 | 本轮 |
|---|---|---|
| DCE 的 nv | `fn.vreg_ty.size()`（含幽灵 vreg） | `ir_func_vreg_count`（meta 就绪即同值）✅（原来用 R44 的「只看使用」口径 -> 164 例差的**主因**） |
| Cmp 折叠 | int（u64 无符号比较）/float 六种 cmp | ✅ |
| Convert 折叠 | Bool / Int（float 安全区截断）/ 定宽（回绕）/ Float（u64 源按无符号） | ✅ |
| Un 折叠 | neg（float/int）/ bitnot / **not**（float 真值） | ✅ |
| Bin 折叠 | int 六种 + float add/sub/mul；定宽结果按 `int_narrow_value` 回绕 | ✅ |
| 常量表 | `const.int` + `const.float`（NaN 真值语义） | ✅ |
| DCE 纯白名单 | 完整 `inst_is_pure`（const.str/field.get/index.get.unchecked/convert-Bool 等；convert→Int 保守不纯） | ✅ |
| 输出 | `set_const_*` 保留原 `ty` 注解；const.float 文本 = `std::format("{}")` 最短往返 | ✅（`opt_float_text` 镜像 `lower_base.float_ir_text`，见 §4 风险） |

配套修一处 inline 层口径：`inl_emit_return` 的融合纯性判据原来用窄表 `IR_PURE_OPS`，
C++ 用完整 `inst_is_pure` —— fold 让 callee 缩小到可内联后，`index.get.unchecked/field.get` 返回融合
会多出一条 `mov`。改用 `opt_fold.opt_inst_pure` 后 `fold→inline` 组合与 C++ 一致。

证据：单 pass oracle `PYADAMAS_OPT_ORACLE=0 PYADAMAS_OPT_ORACLE_D=1`（C++ 只跑 fold_all）
vs `pa --opt=fold` **455/455 逐字节**（修复前 291/455）。

## 3. self_unroll 移植（新增 `selfhost/opt_selfun.py`，C++ `inline.cpp::self_unroll_function`）

- 判据逐条移植：≤3 块/≤24 条/≤2 自调用点/n·sites≤64（layer 1）、≤12/96/4/384（layer 2）；
  返回/槽/形参全 `int|bool`；体内白名单 = load.slot/store.slot/const.int/bin/un/cmp/convert/branch/jump/return；
  自调用点先 `dce_function` 清死指令再扫；每点用**展开前快照**内联一层（复用 `opt_inline.inl_at_nv`，
  本轮把 `InlCtx` 的 `nvcallee` 从 `INL_NV[cidx]` 改成显式参数，自内联时 callee=快照、调用方 vreg 数会增长）；
  layer 1 命中后按 C++ 默认 2 层继续（R53 默认）。
- 文本层差异：C++ 的 `is_generator`/`env_slot>=0`/`eh_regions` 不可见，用白名单 + `handler`/`eh.*` 判据兜底
  （canonical 可解析 IR 上等价；闭包的真差见 §4）。
- 接线：`IR_PASS_ORDER` 在 `inline` 之后插入 `self_unroll`（C++ 相对顺序 #5）；`PIPE_PA[4]="self_unroll"`
  （缺口 21→20 槽）；`--opt=self_unroll` / `--opt=fold,inline,self_unroll` 链可用。

证据：C++ 受控链 oracle `PYADAMAS_OPT_ORACLE_PIPE=ns`（fold 后 inline 链 + self_unroll）vs
`pa --opt=fold,inline,self_unroll` **450/455 逐字节**；5 例差全部是 `capture_*`，
原因 = C++ inline 跳过 `env_slot>=0` 的 callee 而 pa 文本层看不到（R50 已有记录），**不是 self_unroll 的差**
（关掉 self_unroll 时这 5 例同样差）。

## 4. 风险 / 负结论

- **capture_* 5 例（inline 层既有差，非本轮引入）**：需要 lower→IR 的第三个进程内交接项 `env_slot`
  （与 R57 的 vreg_size/handler_flag 同机制），再让 `inline`/`rewrite_direct_calls`/`self_unroll` 用它
  拒绝闭包 callee。修完可让 ns oracle 455/455。
- **fold 行为变化**：`--opt=fold` 不再是 R44/R45 的窄子集（Cmp/Convert/un.not/float/定宽/DCE 白名单/nv
  全按 C++）；依赖旧数字的文档/工具需以「C++ fold_all oracle」为准复核。
- `PYADAMAS_SELF_UNROLL_LAYERS` 逃生门 pa 未接线（无 env 读数接口），固定默认 2 层；`=1` 的逐字节回退未建模。
- `opt_float_text` 与 `lower_base.float_ir_text` 是双份拷贝（plain Python 参考 harness 的 exec 列表只含
  ir/opt 组，不能调 lower 组函数）；改动需两处同步。
- M2 剩余 308 例的主阻断仍是 rc（#27/#30，changed 176/206 例）与 rotate（#18/#26，57/47 例），
  其次是 `promote_globals_in_loops`(#14)/`arg_hoist`(#34)/`cse#1`(#20)。

## 5. rebase 到 master `2d96a8f4`（2026-12-12，canonical 470）

本分支原基于 `3f728e7c`；master 之后已并入 cov/covextra、prodspeed、rc+rotate、speedpa 等轨
（canonical 455 → **470**），并修了 splicer 的 `pc_tail` 裁尾。现已 **rebase 到 master `2d96a8f4`**：

- 冲突仅 4 个文件，全是「追加式」，解法：
  `selfhost/ir_model.py`（`IR_PASS_ORDER` 在 inline 后插 `self_unroll`，保留 master 的 rotate/rc 顺序）、
  `selfhost/opt_pipe.py`（`PIPE_PA` 槽 #5 `self_unroll`，保留 #18/#26/#27/#30）、
  `tools/selfhost_manifest.py`（opt 组追加 `opt_selfun.py`，保留 `opt_rotate/opt_rc` 与 pc 组 `pc_tail.py`）、
  `docs/index.md`（两条 R58 bullet 并存）。
- rebase 后构建 OK、`selfhost_splice.py gen` 通过（master `2d96a8f4` 的 drop_tail 修复生效）；
  **M2 = 352/470（74.9%）**、缺口 **16 槽**、pipe fail-closed 0。
  （rc+rotate 已在 master：R57c 单独报 191/455=42.0%；fold 口径补齐是最大的叠加放大项。）
- 历史：rebase 前曾在 master `137fd866` 上做过一次合并预览，当时因 master 自身 `pc_tail` 裁尾未适配
  导致 L5 拼合 IndentationError（已由 master `2d96a8f4` 修复）；该阻断与本分支改动无关。
- **rebase 后硬闸门全绿**：canonical **470/470 IR + 470/470 asm 零回归**；stage1 **6/6 ACCEPT**
  （L5_full 自编译、L5 canonical 基线 470/470、all_ok）；fixedpoint **P1==P2（3,202,891 行）**
  + stage2==stage3 + 行为等价 16/16；check_size / split_check / docs links+numbers 全过；
  `selfhost_optpipe_check.py` **PASS**。
- rebase 树上重跑单 pass oracle（oracle 从 rebase HEAD 重新构建）：i/li/f/g/d **全 470/470 逐字节**；
  受控链 ns 465/470（5 例即上方已知 inline `env_slot` 差）。

## 6. 复现命令

```bash
# 一键：构建 pa + 零回归 + 单 pass oracle（i/li/f/g/d/ns）+ 语义 A/B + M2（--build-oracle 首次建 C++ oracle）
python3 tools/selfhost_optpipe_check.py --stage0 /src/luo-proj/pyadamas/build/lead/pyadamas \
    --build-oracle
# 已有 oracle（本轮实跑用的二进制）：
python3 tools/selfhost_optpipe_check.py --stage0 /src/luo-proj/pyadamas/build/lead/pyadamas \
    --oracle <oracle_pyadamas>
# 硬闸门
bash tools/selfhost_stage1_frontend.sh --stage0 /src/luo-proj/pyadamas/build/lead/pyadamas --require-stage1
PYADAMAS_BIN=/src/luo-proj/pyadamas/build/lead/pyadamas bash tools/checkall.sh --fixedpoint
bash tests/check_size.sh && python3 tools/selfhost_split_check.py
```

oracle 门控（临时 C++ worktree 内联补丁，验证后还原、不提交）：`PYADAMAS_OPT_ORACLE=i/l/f/g`
（ifconv/licm/forward 单 pass）、`PYADAMAS_OPT_ORACLE_D=1`（只跑 fold_all）、
`PYADAMAS_OPT_ORACLE_PIPE=n/s`（fold 后 inline 链 / self_unroll）。

