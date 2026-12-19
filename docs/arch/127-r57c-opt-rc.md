# 127 — R57c T-OPT：rc_redundant_pairs + rc_immortal_elide 移植（2026-12-12）

> 状态：**落地**（opt-in：`--opt=rc_redundant_pairs|rc_immortal_elide|pipe`；默认路径零调用、产物逐字节不变）。
> 基线：master `3f728e7c`。分支 `p427-opt-rc1`，worktree `/src/luo-proj/.wt/p427-opt-rc1`。
> 对应战役计划（[124-selfhost-replace-cpp-plan.md](124-selfhost-replace-cpp-plan.md)）的 **T-OPT 轨 / M2 主线**；
> 上一轮基础设施与 forward 见 [126-r57-optpipe2.md](126-r57-optpipe2.md)。

## 0. 结论摘要（本机实跑，2026-12-12，stage0 = `/src/luo-proj/pyadamas/build/lead/pyadamas`，canonical 455 例）

| 项 | R57 末 | 本轮（R57c） |
|---|---|---|
| **rc_redundant_pairs（#27）单 pass oracle** | 未移植 | **455/455 逐字节**；changed **152/455** |
| **rc_immortal_elide（#30，含 rc_mark_elide）单 pass oracle** | 未移植 | **455/455 逐字节**；changed **190/455** |
| 受控链 r→m oracle | — | **455/455 逐字节**；changed **247/455** |
| 双实现（plain Python vs pa 编译版 r/m/rm） | — | **1365/1365**；幂等 910/910；结构 0 违规 |
| **M2 进度**（pa `--opt=pipe` == stage0 `ir -O2`） | 97/455（21.3%） | **191/455（42.0%）**；M2 缺口槽 21→**19** |
| 零回归（默认路径） | 455/455 | **IR 455/455 + asm 455/455 逐字节**（run-ok 同基线） |
| 语义 A/B（rc 优化产物 stdout+rc == 未优化） | — | **554/554**（链接跳过 35：stdlib_pymod extern） |
| 硬闸门 | — | canonical 455/455；stage1 6/6 ACCEPT；fixed-point **P1==P2**；check_size/split/docs 全过 |
| `--opt-level=2 --opt-strict` | fail-closed | fail-closed（rc=2「缺 C++ 槽 #5」，缺口 19 槽如实拒绝） |

## 1. 移植内容（`selfhost/opt_rc.py`，C++ `src/opt/rc.cpp`）

- **rc_redundant_pairs（C++ #27）**：`temp(v)`…`temp_take(v)` 成对抵消。形态 1b（0.532：同块、
  中间只允许「不碰临时栈 + 不分配/不抛」的指令）与形态 1（严格相邻）两轮循环，
  与 C++ 的 `for/erase/--i` 语义逐字对应（含第一轮「temp 之后全是安全指令时 break 外层」的
  边界行为）。判据 `touches_temp_stack` = RcTemp/RcTempTake/RcCleanup；
  `safe_between_temp_and_take` = 纯内存写白名单（store.slot/store.global/store.extern/
  field.set/ptr.store/index.set.unchecked）+ `optdetail::inst_is_pure` 逐条移植
  （Bin 按 dst 类型分 str/complex、float、int 安全集；Convert 按目标类型 + 无 fn 上下文的
  `opt_may_raise` 保守口径）。
- **rc_immortal_elide（C++ #30）**：数据流证明 vreg/槽恒为 immortal 对象或 NULL 时删掉其
  inc/dec/temp。门禁（has_handlers / is_generator / alt_entry_block）、Setjmp/EhLandingPad
  直接放弃、cand 槽（ir_is_heap(slot_ty) 且非形参/非 env 槽/不取址）、stat vreg
  （单字节 ASCII str 字面量 / int 0 / str[str] 下标结果 + Mov 常量传播到不动点）、
  块级 must 数据流（入口 cand、其余前驱交，轮数上限 `nb*2+8` 超限整函数放弃）、
  按收敛入口状态重写删除 RC 调用 —— 全部逐条对应 C++。尾部同 C++ 调 **rc_mark_elide**
  （R25：mark/cleanup 空区间消除，全函数使用计数 + 同块唯一 cleanup 判据）。
- 注册/接线：`IR_PASS_ORDER` + `ir_run_pass` 追加两 pass；`opt_apply` 支持单 pass 与逗号链；
  `opt_pipe.PIPE_PA` #27/#30 接上（缺口 21→19）；`--opt-report` 增加两 pass 统计。

### 1.1 文本不可见知识的交接（与 R57 的 vreg_size/handler_flags 同机制）

C++ pass 读 `IRModule.strings[i].is_bytes`（`char_tab_const` 要求 `!is_bytes`）——
canonical IR dump **不打印** is_bytes，单字节 ASCII `bytes` 字面量与 `str` 字面量文本相同。
因此 lower 侧新增 `STRBYTES_POOL`/`lower_str_bytes()`，`ir_set_opt_meta` 增加第三参，
`ir_optmeta.ir_str_is_bytes(idx)` 供 pass 查询；plain Python 参考实现无交接时退回 is_bytes=0
（语料实测无「单字节 ASCII bytes 字面量参与 RC」的用例，双实现 455/455 一致）。

以下 C++ 字段评估为**不需要**交接：
- `fn.env_slot` 排除：lower 分配 env 槽的类型恒为 `unknown`，`ir_is_heap(unknown)=false` 已排除；
- `fn.is_generator` / `fn.alt_entry_block` 门禁：canonical 455 语料实测无生成器（pa canonical
  路径也不支持 yield）；version_bounds_affine 在语料命中 0（R57 实测），alt_entry_block 恒 0。

## 2. 验证口径（复现命令）

```bash
# 一键（oracle 复用已构建：--oracle /tmp/rc1/oracle；或 --build-oracle 临时 worktree 构建）
python3 tools/selfhost_rc_check.py --stage0 /src/luo-proj/pyadamas/build/lead/pyadamas \
    --oracle /tmp/rc1/oracle --work /src/luo-proj/.rcwork-rc1
# 单点：pa 单 pass 与 C++ 单 pass 差分
build/stage0/pyadamas build -O1 -o /tmp/pa <(python3 tools/selfhost_manifest.py --emit compiler)
PYADAMAS_OPT_ORACLE=r build/lead/pyadamas ir -O0 <case> > /tmp/o.ir     # C++ rc_redundant_pairs
PYADAMAS_OPT_ORACLE=m build/lead/pyadamas ir -O0 <case> > /tmp/o2.ir    # C++ rc_immortal_elide
/tmp/pa <case> /tmp/x.s --mode=canonical --opt=rc_redundant_pairs && diff /tmp/o.ir /tmp/x.s.ir
```

- oracle 模式（`PYADAMAS_OPT_ORACLE`，`tools/selfhost_rc_check.py --build-oracle` 临时 worktree
  + env 门控，验证后删除）：`r`=rc_redundant_pairs、`m`=rc_immortal_elide、`rm`=两者按 C++
  相对顺序；`t/l/i/f/g` 沿用 R57 口径。
- 闸门：`tools/selfhost_asm_diff.sh ... --canonical`（canonical 455/455 IR+asm）、
  `tools/selfhost_stage1_frontend.sh`（stage1 6/6）、`tools/checkall.sh --fixedpoint`
  （P1==P2 / stage2==stage3 / 行为等价）、`tests/check_size.sh`、`tools/selfhost_split_check.py`。

## 3. 风险 / 负结论 / 未验证

- **M2 仍差 19 槽**，剩余缺口（按本轮报告）：#5 self_unroll、#6 exc_direct、#9 unroll_const_loops、
  #11 fuse_dict_bump、#12/#15 fuse_dict_tryget、#14 promote_globals_in_loops、
  #17 version_bounds_function、#18/#26 rotate_loops、#20 cse#1、#21 dedup_block_loads、
  #22 cse#2、#23 thread_jump_blocks、#28 parity_fuse、#29 rc_unknown_specialize、
  #32 list_data_ptr、#33 and_chain、#34 arg_hoist。
- **CallRt 的 idx（DictTryGet 运行时直写帧槽）文本不可见**：rc_immortal 数据流里 C++ 对
  `CallRt && idx>=0` 会清槽惰性，本实现（text 口径）无此步。DictTryGet 只由 fuse_dict_tryget
  （#12/#15，pa 未移植）产生，canonical -O0 与单 pass oracle 输入都不含它，故本轮 455/455 不受
  影响；**移植 dict_fuse 时必须先给该指令补文本可表示形式**（或交接 idx），否则 rc_immortal
  会漏清、与 C++ 产物分叉。
- **is_generator / alt_entry_block 门禁未建模**：语料不覆盖；后续若 pa lower 支持 yield，或
  ILV 移植真的在非语料输入上生成第二入口，需要补进程内交接（IRFunc 增加 flag），否则
  rc_immortal 会在这些函数上多做优化（安全性未证）。
- rc_immortal 的 `ir_is_heap` 文本面：非堆白名单 = C++ ty_kind_traits 的非堆 kind 显示名；
  Optional（"X | None"）递归、Union（"A | B"）非堆。语料槽类型实测无 ` | ` 形态；若将来
  出现 Union 含 None（文本与 Optional 同形），需 typecheck 侧交接消歧。
- 本轮未改 C++/runtime，未跑 ASan/difftest（只改 selfhost/ tools/ docs/；T4 自举闸门与
  fixed-point 已覆盖）。

## 4. 下一步（M2 顺序）

1. 按命中面继续：rotate_loops #18/#26（CFG 形状；须在 BCE/ILV 之后、RC 之前）→ cse #20/#22
   → parity_fuse #28 → rc_unknown_specialize #29 → arg_hoist #34。
2. fuse_dict_tryget/fuse_dict_bump（#12/#15）先解决 CallRt idx 的文本表示（见 §3）。
3. list_data_ptr/and_chain/arg_hoist 属「尾部形态」槽，需前序 CFG 槽就位后逐 slot 对拍。
4. 全链逐字节前复核 fold/DCE 口径（R48 已知 149/389 例宽松 nv 差）。
