# 172 — R74：自举模块编译链余项（72 例 fail-closed 的族修复）

> R74 任务：R73 模块链已把「canonical 接受但链接失败」的 98 例中 25 例转绿，
> 剩余 72 例卡在「模块源码本身被自举前端拒绝」（build rc=3）。本轮按首错族修复，
> 目标再接住 ≥15 例（parity ≥40），并保持 canonical/split/size/fixedpoint 全绿。
> 本树：worktree `/src/luo-proj/.wt/r74-modules2`（分支 `r74-modules2`），基线 master `edacbf0d`。
> 相关：[171 R73 模块链](171-r73-selfhost-modules.md)、[165 回退矩阵](165-r72-fallback-matrix.md)。

## 0. 结论

1. **模块 e2e parity 25 → 72/98（+47）**：`tools/selfhost_module_e2e.py` 98 例候选中，
   seed（stage0 -O2 编 L5）build 成功且运行 stdout+rc 与 stage0 逐字节一致 72 例；
   fail-closed rc=3 从 72 降到 21；process_fail=0；divergence=5（1 例 R73 已知债
   `202_return_type_holes`，4 例本轮新暴露的 canonical 语义债，见 §4）。
2. **canonical 单文件发射零回归**：`selfhost_asm_diff.sh --canonical` pass=572 fail=0
   ir_ok=572 total_asm_lines=674,953（与 R73 完全一致，IR+asm 逐字节）。
3. **拆分/规模不变式**：`selfhost_split_check.py` rc=0（6 组逆变换 + 顺序契约 + 每段
   <=1200 行；lower 组 62 段）；`tests/check_size.sh` 通过、`tests/check_binary_size.sh` OK。
4. **固定点**：seed O2 22518432B sha256=d75be483…；`selfhost_seed.sh --verify --no-rebuild`
   P1==P2 + stage2==stage3 PASS（见 §5）。

## 1. 修复的族（按首错归桶）

| 族 | 例数 | 修法（selfhost） |
|---|---|---|
| `annotation Name(file)` | 15 | `ANN_BARE_TYS` 增 `file|file`、`sup_ty(IR_FILE)=1`（csv/configparser/tempfile 的 `f: file`） |
| class never constructed | 25 | `lower_expr.cls_prescan` 不再对「未构造/未作基类/未作类值/无装饰器」的类 fail-closed：stage0 本就发射其 ctor 包装/类对象/元数据（实测 IR），改为一律按普通类降级 |
| `unary not on unknown` | 6 | `lower_expr2` 的 `not` 增 unknown 分支 → `pa_truth_unknown` + `un.not` |
| implicit field `= []` 洞证据 | 4 | `lower_import.imp_hole_scan_stmts` 的 FOR 体：bytes 迭代元素记 int（hashlib/hmac 的 `for b in data: self.data.append(b)`） |
| `__pa_b64encode`/`__pa_b64decode`/`__pa_sha256`/`__pa_any_items`/`__pa_capwords`/`__pa_tb_frames`/`__pa_exc_is_a`/`__pa_close` | 11 | 新增 intrinsic 发射（`lower_builtin3` 尾段 + asm `GENERIC_RTS` 注册；堆返回进临时栈 = borrowed） |
| `float()/int()/str() on unknown`、`str() on UUID` | 5 | `pa_any_to_f64`/`pa_any_to_i64`/`pa_str_any`；本模块用户类 `str()` 复用 print 的 dunder_str 助手 |
| `isinstance target set` | 2 | `gen_builtin_isinstance` 增 set 目标 |
| `in tuple[str, str, str]` | 1 | `gen_contains` 增固定 tuple 分支（stage0 通用 ListContains + key_kind） |
| `list(unknown)`、`list[unknown].pop`、`int(unknown)`、`range(unknown)` | 4 | 分别接 `pa_any_iter_list` / unknown 元素 pop（注册表 retain 口径）/ `pa_any_to_i64` / range 实参 unknown 放行 |
| `import random member getrandbits` | 4 | `random|getrandbits|randrange` rng-首参手工装配（rt 签名带 0 哨兵） |
| `bytes augassign on non-name target` | 3 | 属性目标 `self.buf += data`：field.get → BytesConcat → assign_to（store_field retain 口径） |
| `tuple unpack arity mismatch`（list[str] 源） | 2 | `infer_tuple_targets` 增 list 源分支（urllib.parse） |
| `file` 属性（`.name/.mode/.encoding/.errors/.closed`） | 7 | `lower_expr`/`lower_expr2` + `pa_file_*` rt |
| `super()` 基类直调 | 5 | `lower_promote` 的 `gen_super_method_call`：零参 super() 取 MRO[1] 基类实现直接调用（configparser） |
| 容器元素域转换 | 1 | 新增 `lower_promote` 段：`bad_elem_container` + `promote_container`（list[int]→list[float] 拷贝循环）+ `bind_coerce_ty` 接入 pymod/方法/直调绑定（statistics.quantiles） |
| 显式 `list[unknown]` 注解被误回填 | 1（修 SIGSEGV） | `lower_infer2.lh_collect_cands`：显式容器注解（Subscript）不是 stage0 可回填洞，只有裸 `list`/`dict` 或无注解空字面量才按使用点证据细化（struct.py 的 `vals: list[unknown]` 曾细化成 list[bytes] → bool 追加按 bytes 元素 retain 裸 1 → 退出释放 SIGSEGV） |

## 2. 拆分/规模同步

- 行限触顶后切出：`lower_ir_a`（注解表/ann_*/sup_ty）、`lower_op_a`（big/compare/contains/
  truth/boolop/ifexp）、`lower_promote`（容器 promote + bind_coerce_ty + super 直调，新尾段）、
  `lower_native_a`、`lower_pymod_a`、`lower_op_method_a`、`lower_call_c`、`lower_builtin2_a`。
- `tools/selfhost_manifest.py`（emit 顺序唯一来源）与 `tools/selfhost_split_check.py`
  （GROUPS + POST_SPLIT_EDITS 的 asm/lower rebuilt sha）同步；`split_check` 必须看真实退出码。

## 3. 复现

```bash
cmake -S . -B build/r74-modules2 -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/r74-modules2 -j8
TMPDIR=$PWD/build/r74-modules2/tmp bash tools/selfhost_seed.sh \
    --stage0 build/r74-modules2/pyadamas --rt-o build/r74-modules2/rt.o --out build/r74-modules2/seed
python3 tools/selfhost_module_e2e.py --seed build/r74-modules2/seed/seed \
    --stage0 build/r74-modules2/pyadamas --from-matrix /src/luo-proj/pyadamas/build/r72-fallback/matrix.json \
    --min-pass 40 --check-table
bash tools/selfhost_asm_diff.sh build/r74-modules2/pyadamas --canonical --run-sample 5
python3 tools/selfhost_split_check.py && bash tests/check_size.sh
bash tools/selfhost_seed.sh --verify --no-rebuild --stage0 build/r74-modules2/pyadamas \
    --rt-o build/r74-modules2/rt.o --out build/r74-modules2/seed
```

## 4. 剩余负结论（R74 结束时仍 fail-closed / divergence）

**仍 rc=3 的 21 例（5 族）**：

| 族 | 例数 | 阻塞原因 |
|---|---|---|
| `statement leaf CImport <mod> [as _c]` | 13 | tempfile(6)/shutil(4)/gzip(2)/linalg(1)：C 互操作（`.cpya` 声明、`@extern` 链接符号、`ptr[T]`/`ptr` out 参数、`.s` 里 SysV 编组、链接 glue C）在自举侧未建模；需整套 cffi 面，非本轮可接 |
| `method call .setFormatter rty=unknown` | 2 | logging.py 的 unknown 接收者方法调用 = stage0 的*动态方法调用*车道（运行期按名字解析 + 单态缓存 + shim ABI），自举侧未建模 |
| `expr bin Yield outside generator` | 1 | calendar.py 的 `" ".join(formatweekday(i, width) for i in range(7))`：生成器表达式物化未建模（canonical 走 desugar 合成函数；模块源码路径暴露） |
| `sys.exc_info()` | 1 | traceback.py：sys.exc_info 元组返回面未建模（解包/异常值） |
| `implicit field WeakSet._refs initializer local alive` | 3 | weakref.py：隐式字段初值是「局部名持有 list 洞」（`alive = []` → append 证据），局部洞证据链未接 |

**5 例 divergence（build 成功但与 stage0 输出不一致；不参与 parity 判定，单独列）**：

- `202_return_type_holes.py`（R73 已存在）：unknown 域 float 盒/裸位解释债（`2.5` vs `9216616637413720064`）。
- `324_struct.py`：`(42,)` vs `(42)` —— 变长 tuple 单元素 repr 的逗号口径。
- `330_type_tags_pprint.py` / `372_pprint.py`：`(1, 2, 3)`/`()` vs `[1, 2, 3]`/`[]` —— unknown 域 tuple/list 运行期区分（tuple 的 RC_ITUPLE marked 位在「tuple(list) 复制 + retype」路径不置位；pprint 的 isinstance 分派因此退化）。
- `473_string_template_opt.py`：`9500` vs `12000` —— string.Template._substitute 在模块路径的结果长度错（模板 500 次重复时替换长度不对；具体在 regex/str 面，待专项）。

这些属 canonical 语义面质量债，与 R73 的 202 同类：先记录、不静默。
