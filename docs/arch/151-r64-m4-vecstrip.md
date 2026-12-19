# 151 — R64 M4 子轨：向量化/入口剥离等混合残族归因 + ord 融合/编组修复（2026-12-12）

> 基线 master `7abebd21`（R63 末：M4 93.7% = 536/572）。worktree 分支 `r64/m4-vecstrip`。
> 口径：`python3 tools/selfhost_o2_asm_match.py --stage0 build/r64/pyadamas`（contract env +
> `PYADAMAS_STDLIB`；pa = `selfhost_manifest.py --emit compiler` 经 stage0 `build -O1`，572 例
> `tests/selfhost/asm_cases`，pa `<src> <out.s> --mode=canonical --opt-level=2` vs stage0 `asm -O2`
> stdout 逐字节）。-O0 零回归 = `tools/selfhost_asm_diff.sh build/r64/pyadamas --canonical`。

## 0. 结论

| 指标 | 基线 `7abebd21` | 本轨 tip |
|---|---|---|
| **M4**（pa -O2 asm == stage0 -O2 asm） | 536/572（93.7%） | **545/572（95.3%，+9）** |
| canonical -O0（IR+asm 逐字节 + 运行等价） | 572/572 | **572/572（零回归）** |
| `selfhost_split_check.py` | OK | **OK**（指纹已同步） |

提交（3 个，分支保留）：
- `c08931c7` ord(s[i]) 融合（+5：ordchr_roundtrip / ordchr_sum_ascii / str_cr_literal / stridx_expr / stridx_loop）
- `4f3e482d` native rt 浮点实参 movsd 编组（+1：from_math_import）+ can_fuse gc_scan_slot_ 跨函数残留语义（+3：gen_loop_control / gen_nested_iter / gen_nested_loops）
- `4aba05bf` 拆分段行限/指纹同步（纯交付整理，无行为变化）

## 1. 已复刻（全部是 stage0 的确定性发射形态，纯 IR 结构判据、无程序特判）

1. **ord(s[i]) 融合**（`asm_o2_idx.o2_ord_fuse` = stage0 `inline_containers.cpp`
   `try_fuse_ord_index`，`--opt-level>=2` 门控）：`index.get(str)` 结果单次使用且不跨块、
   唯一使用者是紧邻 `call.rt pa_ord` 时合成一条：ASCII 快路径 `len/pub/data` 检查 +
   `movzbq` 直取字节；慢路径仍 `pa_str_char_at` + `pa_ord`（负下标/越界/非 ASCII 语义不变）。
   函数内有浮点提升槽时保守关（stage0 同判据：调用点 spill 掩码按指令位置算）。+5 例。
2. **native rt 浮点实参编组**：stage0 `emit_arg` 对浮点实参一律 `movsd`（reg→reg 也是），
   pa 走 `move_fp` 会发 `movapd`。改用 `movsd`。+1 例。
3. **can_fuse 的 `gc_scan_slot_` 跨函数残留语义**：stage0 `backend/block.cpp` 的生成器分支
   只 `assign` 空 `slot_reg`、**不重置** `gc_scan_slot_`（非生成器分支最终值 =
   `frame_.owned + frame_.scan`）。故生成器 resume 函数沿用上一个非生成器函数的 GC 扫描槽集，
   落到槽里的生产者（如 `pa_rc_mark` 结果）不融合、按普通 store.slot 发。pa 之前无此残留态、
   过度融合。复刻后 +3 例（三个 gen* 用例）。

## 2. 剩余 27 例归因（首差族，`--diff` 实测）

| 族 | 例数 | 首差形态（stage0 vs pa） | 结论 |
|---|---|---|---|
| **向量化** PYADAMAS_VECT | 7 | stage0 发 `# VECT generic loop (PYADAMAS_VECT): SSE2 2-lane map/reduction`（部分再叠 AVX512 8-lane 运行期派发 `pa_cpu_avx512`），pa 整段缺失 | **负结论**：需移植 `backend/vect*.cpp`（planner/alias/hoist/avx2/avx512/masked 等 ~数十文件/上万行）的判据与逐句发射，远超单轨 40min 量级；单独 3 例（for_range_expr 族）也被 div-const 先挡 |
| **入口剥离** ENTRY_PEEL | 3 | stage0 序言前 `cmpq $K, %rdi` + `jl .Lfr_N`、bb0 不发射、函数尾 `.Lfr_N:` 快速 `mov %rdi,%rax; ret`（cfi remember_state/def_cfa_offset 8）；pa 照常发射 bb0 派发 | **负结论**：形态已完整定位（`class_exception_flat`/`rec_fib`/`unary_neg`），但需改 emit_func 的序言/块循环/布局禁用（peel.ok 时保持 IR 序）/fresh 标签与 debug 行表（`Ldbg` 编号整体前移），触及面大，本轮未做 |
| **常数除法/取模** | 3 | `calls_div_args`/`for_nested_if`/`for_range_expr`：stage0 直接带符号魔数（如 `0x999999999999999a`）；pa 先发 abs/符号还原序列（`sarq $63` xor/sub）再走无符号魔数（`0x6666666666666667`） | 需逐位复刻 `backend/div_const.cpp` 的有符号魔数选择（含 `divmulhi`/被除数非负判据），本轮未做 |
| **帧尺寸/槽偏移** | 6 | `subq $184,%rsp` vs `$168`（boolval_float_or）、`$152` vs `$136`（fp_loop_sum）、`$272` vs `$240`（gen_yield_none）、`$176` vs `$112`（param_reassign_swap）、`$160` vs `$96`（str_cmp_lt_basic）、for_iter_local_counter 整段帧记录/帧大小差异 | 混合：多为 inline append 槽 owned 标记/帧记录条目与 -O2 槽提升的交互，未见单点判据，本轮未做 |
| **global 临时槽编号偏移** | 4 | `movq %rax, 88(%rsp)` vs `80(%rsp)`（fp_params_ret/infer_empty_list_global/sum_float_accum）、`88` vs `72`（nested_def_float）：单个 vreg 的栈槽号差 1–2 格 | 疑似 stage0 为某个 vreg 多分配了一个槽（vreg_slot 分配序），需逐函数追分配差，本轮未做 |
| **inline append owned / scanmask** | 2 | `builtin_minmax`：stage0 帧记录里 `leaq 272(%rsp)`+owned 表项，pa 写 0；`unk_dyn_call`：`.Lscanmask0 .quad 0x780` vs `0x380` | 与 R63 记录的「inline 追加槽 owned 标记（IR 不可见，需 opt_inline 旁路）」同族，未做 |
| **fpslot 过度 spill** | 1 | `capture_float`：pa 在 index.get 慢路径 `call pa_list_get` 前后多 `movsd %xmm8,16(%rsp)/reload`，stage0 不发 | 疑似 fpslot live-after 掩码在 index 内联慢路径上的边界差，未做 |
| **str 比较快路径操作数** | 1 | `tuple_class_mixed`：stage0 快路径直接用 %r13 作基址（慢路径才 `mov %r13,%rdi`），pa 提前搬 %rdi | 单例，未做 |

## 3. 口径说明

- 失配判据为整文件逐字节；+9 = 原 36 例失配中 9 例翻绿（36→27，无新增失配）。
- 三个提交都跑过：M4 全量 572 例对拍、`selfhost_asm_diff.sh --canonical`（572/572，IR+asm 逐字节，
  674,736 行）、`selfhost_split_check.py`（行限/顺序契约/逆变换/顶层名字，OK）。
- 拆分段改动同步：`asm_o2_idx.py`（o2_ord_fuse）、`asm_emit.py`（movsd 编组）、`asm_parse_meta.py`/
  `asm_analysis.py`/`asm_o2.py`（gc_scan 残留）、manifest/split 指纹。
