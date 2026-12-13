# R73 P0：自举按生产 type_tags 口径发射（contract_mask + mixed 全修）

> 任务：R72 回退矩阵 17 例 P0 中的 4 例 contract_mask + 1 例 mixed（docs/arch/165 §4.4/§4.5）。
> 结论：**5 例全部转绿**（P0 17 -> 12，剩余 12 例均为 lowering_divergence，本轮未碰）；
> 契约档（`PYADAMAS_TYPE_TAGS=0`）产物逐字节不变（canonical 572/572、M4 不回归）；
> stage2 固定点 PASS；矩阵接受面 425/767 不变。

## 1. 根因（contract_mask 4 例）

R72 结论：`P0 候选` 里 4 例在「contract ENV」（`PYADAMAS_TYPE_TAGS=0` 等）下 C++ `ir -O0`
与 pa `.ir` **逐字节相同**，但生产默认 `build -O2` 语义不同。根因链：

1. stage0 的 type_tags 是**按需自动开**（`src/driver/program_opts.cpp`
   `program_wants_type_tags`）：源码含子串 `isinstance` 且未显式 `=0` 时整程序开；
   `lang_gaps` 触发时强制开；`PYADAMAS_TYPE_TAGS=1/0` 是强制三态。
2. pa 的 canonical lower 只复刻了 `lang_gaps` 判定（R59 m4-parity），**没有**生产按需
   判定；isinstance 的 unknown 值域内建目标按 TYPE_TAGS=0 口径折叠成 const false/探针，
   于是 `o: object = 1; isinstance(o, int)` pa=False、C++=True（静默错值）。
3. 类型标签打开后，IR 与契约档**相同**（标签是表示层/asm 侧），但 asm 侧缺
   stage0 `backend/call_inst.cpp` 的 P2 变体：`pa_repr_any_t`/`pa_print_any_repr_t`/
   `pa_any_iter_list_t`/`pa_any_dict_items`(tag 实参)/`pa_any_type_is`；也缺
   **间接调用**的 ptag 侧信道（模块级函数经全局函数值调用，如 `h(None)`）；
   且 type_tags 档 `const.none`/bool 常量 tag 仍发 INT、unknown RC 内联堆判据仍按
   `tag>=3`（6/7 = NONE/BOOL 被误当指针 -> SIGSEGV）。

## 2. 根因（mixed 1 例 inline_dict_smoke）

`memo = {}`（模块级空 dict）+ `memo[i] = i*i+r` 后 `for k in memo:`：stage0 typecheck 是
「先回填空容器洞、后 hoist_globals」，pa 的 `infer_module_globals` 在
`refine_empty_globals` **之前**已把循环变量全局定型为旧具体类型（str），此后洞被细化成
`dict[int, int]` 但 for-target 退化不再重跑 -> 全局 k 仍是 str，把 int 键按 str 存/查 ->
SIGSEGV。

## 3. 改动

| 文件 | 内容 |
|---|---|
| `selfhost/lower_import.py` | `TYPE_TAGS` + `tt_compute`/`tt_env`（stage0 优先级复刻：lang_gaps 强制开 > env=1 > env=0 > 源码含 isinstance 按需）；`lower_type_tags()` 进程内交接 |
| `selfhost/lower_op.py` | type_tags 档 isinstance 的 unknown/联合值域内建目标改发 `pa_any_type_is(v, 0, code)`（`tt_type_code` = PaTypeCode） |
| `selfhost/asm_sort.py` | `tag_rt_call`（5 个 P2 类型内省 tag 变体）、`emit_indirect_ptag`（间接调用按静态签名传 ptag 数组 + `%rdx` 返回 tag）、`gen_rc_unknown_tagged`（type_tags 堆判据 3..5/>=8，6/7 非堆） |
| `selfhost/asm_emit.py` | gen_call_rt 接 `tag_rt_call` |
| `selfhost/asm_func.py` | gen_call_indirect 接 `emit_indirect_ptag`/`emit_ptag_call_post` + unknown 返回读 `%rdx` tag |
| `selfhost/asm_emit_alu.py` | type_tags 档 `const.none` -> NONE(6) tag、bool 常量 -> BOOL(7) |
| `selfhost/asm_parse.py` / `selfhost/pc_irfast.py` | type_tags 交接触点改 `lower_type_tags()`（IR 文本/快加载两路同源） |
| `selfhost/lower_mod.py` / `lower_mod2.py` | `for_fix_after_refine`：洞细化后按最终可迭代类型重跑模块级 for-target 全局退化（只退化冲突项，与 stage0 declare 同口径） |
| `tools/selfhost_split_check.py` | asm/lower/pa_compiler 三组 rebuilt sha 登记 |

拆分契约：全部改动用例段 <=1200 行（最大 lower_import 1196 / lower_mod2 1198 / lower_op 1193 /
asm_emit 1175 / asm_sort 1060 / asm_func 1191 / asm_emit_alu 1197）；
`tools/selfhost_split_check.py` OK；未新增拆分段，`tools/selfhost_manifest.py` 无需改。

## 4. 数字（本树实跑，口径见下）

### 4.1 P0（`tools/selfhost_fallback_matrix.py matrix/bugs`，stage0=e38afdfa 构建）

| 指标 | 修前（R72 bugs.json） | 修后 |
|---|---|---|
| P0 候选 | 17 | **12** |
| contract_mask | 4 | **0** |
| mixed | 1 | **0** |
| lowering_divergence | 12 | 12（未动） |
| stdout+rc 相同 | 310 | **315** |
| pa 接受（canonical） | 425 | 425 |
| pa 拒绝 / 链接失败 | 342 / 98 | 342 / 98 |

5 例逐例（`tests/run`，生产默认 env = 用例头开关，无 contract ENV）：

| 用例 | 修前 | 修后 |
|---|---|---|
| 329_type_tags_repr.py | L1 `None`->`0` | **MATCH（19/19 行）** |
| 331_type_tags_rc.py | L3 `(7, 8)`->`[7, 8]` | **MATCH（5/5）** |
| isinstance_dynamic.py | `0 0 0 0` | **MATCH（3/3）** |
| isinstance_neg_branch.py | SIGSEGV(139) | **MATCH（5/5）** |
| inline_dict_smoke.py | SIGSEGV(139) | **MATCH（48/48）** |

### 4.2 闸门

- canonical（`tools/selfhost_asm_diff.sh --canonical`，contract ENV）：**572/572 pass，ir_ok=572，
  runtime_ok=572，总 asm 行 674953（与修前逐字节相同口径）**。
- stage2 固定点（`tools/selfhost_seed.sh --verify`）：**P1==P2（5,581,976 行 asm 逐字节），
  stage2==stage3（二进制逐字节）**。L5 自身含 `isinstance` 子串 -> 自举链现在也在 type_tags
  档下自洽（此前自举产物是契约档发射）。
- M4（`tools/selfhost_o2_asm_match.py`，pa=-O1 构建）：**567/572（99.1%），失配 5 例——与修前完全一致**。
  contract ENV 下 TYPE_TAGS=0，本改动的 type_tags 分支零调用。

## 5. 负结论 / 剩余风险

1. **剩余 12 例 P0 均为 lowering_divergence**（IR 契约口径下就与 C++ 不同，不是表示层开关），
   不在本任务文件范围（涉及 lower_infer/lower_stmt 等）；清单见 `build/.../bugs.json`。
2. **接受面未变**：type_tags 按需开启覆盖了 30 个含 `isinstance` 的 tests/run 文件，矩阵
   accepted/rejected/link-fail（425/342/98）与修前完全相同——asm 侧 P2 变体补齐后没有引入
   新拒绝；也没有新增 P0。
3. **C++ stage0 的已知口径坑**：`str | None` 值的 `== <字面量>` 在 stage0 -O0/-O2 都降成
   **指针比较**（实测 `os.getenv(...) == "1"` 恒 false，CPython/pa 为 true）。L5 自身由 stage0
   编译，故 env 读取必须先收窄成静态 `str` 再比字面量（`lower_import.tt_env` 的 `v2: str = v`）。
   这是 C++ 侧既有缺陷，不在本任务范围，但任何 L5 新代码都要避开该形态。
4. **性能面未测**：每次 canonical 编译多一次源码扫描（`read_source` + 子串查找，3MB 的 L5 约
   数 ms）；P1/P2 发射时间在共享负载下波动大（61-113s），不做结论。

## 6. 复现

```bash
# 构建 + seed
cmake -S . -B build/r73-p0-contract -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/r73-p0-contract -j8
export TMPDIR=$PWD/build/r73-p0-contract/tmp
bash tools/selfhost_seed.sh --stage0 build/r73-p0-contract/pyadamas --out build/r73-p0-contract/seed --skip-split-check
# P0 矩阵 + 归因（P0 17 -> 12）
python3 tools/selfhost_fallback_matrix.py matrix --stage0 build/r73-p0-contract/pyadamas \
    --seed build/r73-p0-contract/seed/seed --rt-o build/r73-p0-contract/rt.o --jobs 16 --work build/r73-p0-contract/matrix-full
python3 tools/selfhost_fallback_matrix.py bugs ... --work build/r73-p0-contract/matrix-full
# 闸门
bash tools/selfhost_asm_diff.sh build/r73-p0-contract/pyadamas --canonical
bash tools/selfhost_seed.sh --stage0 build/r73-p0-contract/pyadamas --out build/r73-p0-contract/seed --verify --no-rebuild
python3 tools/selfhost_o2_asm_match.py --stage0 build/r73-p0-contract/pyadamas --work build/r73-p0-contract/m4 --jobs 16
python3 tools/selfhost_split_check.py
```
