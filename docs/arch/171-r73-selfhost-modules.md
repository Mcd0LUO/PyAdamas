# 168 — R73：自举编译器的模块编译链（纯 Python stdlib/用户模块）

> R73 任务：补自举编译器的纯 Python stdlib/模块编译链，接住 R72 矩阵里「canonical 接受
> 但链接失败」的 98 例（97 例缺 `pyadamas$<mod>$v$0$` 模块符号 + 1 例汇编错误）。
> 本树：worktree `/src/luo-proj/.wt/r73-modules`（分支 `r73-modules`），基线 master `e38afdfa`。
> 相关：[166 R72 CLI](166-r72-selfhost-cli.md)、[165 R72 回退矩阵](165-r72-fallback-matrix.md)、
> [164 切换通道](164-r72-selfhost-switch.md)、[167 R72 结果](167-r72-results.md)。

## 0. 结论

1. **自举前端现在有模块编译链**：入口 `.s` 里的 `pyadamas$<enc(mod)>$v$0$` 模块符号闭包
   → 递归解析模块源码 → **模块模式** canonical 发射 `.s`（`__pa_init` + 模块前缀符号）
   → `as` 成 `.o`（内容哈希缓存）→ 链接时与入口 `.o` 一起交给 `cc`。`build/run/check` 全部接入；
   `asm` 仍按契约只发单文件 `.s`。
2. **验收达标**：R72 的 98 例「接受但链接失败」里 **25 例**经 `seed build` 成功且运行
   stdout+rc 与 C++ stage0 逐字节一致（下限 20）；1 例（`202_return_type_holes.py`）能构建但
   输出不一致（**已存在的 canonical 语义债**，见 §5.2）；72 例仍 fail-closed rc=3（模块源码
   被自举前端拒绝，见 §5.1）；过程失败 0。
3. **canonical 单文件发射路径零改动**：572/572 canonical 用例 IR+asm 逐字节不变
   （`selfhost_asm_diff.sh --canonical`：pass=572 fail=0 ir_ok=572 total_asm_lines=674,953）。
4. 顺带修掉 R72 的 1 例汇编错误（`any_callback_float_ret`：unknown 槽提升到通用寄存器后
   浮点值 `movsd` 到 GPR 非法；`move_fp` 对 GPR 侧改按位 `movq`，`float` 返回 + unknown vreg
   按位搬 `%xmm0`）。

## 1. 现状（R72 末）与目标

- 自举前端（seed）只发**单文件** `.s`；C++ 驱动（`src/driver/build.cpp` + `src/lower/module/`）
  才是多模块流水线：`resolve_import_source` 按模块表/搜索路径找到 `stdlib/<source>`，`visit_unit`
  递归发现 import，`build_unit` 每个模块 `lower_module(is_entry=false)` → `.s` → `as` →
  `modcache/<mangled>-v0-<hash>-…/mod.o`，`link_program` 把 `p.order` 全部 `.o` + `rt.o` 链接。
- R72 矩阵（767 例）：C++ 全接受；seed canonical 接受 425，其中 327 可链接、**98 例链接失败**
  （97 例缺模块符号 + 1 例汇编错误）。R72 CLI 对模块符号显式 fail-closed rc=3（回退 stage0 信号）。
- 目标：在自举驱动侧实现**等价子集**，让这些用例能由自举前端 build+run，且不动机器无关的
  canonical 单文件发射。

## 2. 实现（自举侧，全部在 selfhost/）

### 2.1 模块模式状态（`asm_parse_meta.py`）

`MOD_NAME[0]`（模块运行时名，入口 `"__main__"`）/ `MOD_ENTRY[0]` / `MOD_SYM[0]`
（符号前缀：入口 = `ENTRY_SYM`；非入口 = `module_prefix(name)` = `pyadamas$<enc>$v$0`）三份
模块级状态，`mod_mode_set(name, is_entry)` 设置；`mod_entry_fn_name()`/`mod_entry_ret_ty()`/
`mod_is_toplevel_label()` 提供入口 vs 模块差异。默认值 = 入口单文件口径 ⇒ 不调用时产物逐字节不变。

### 2.2 lower 侧（新增 `lower_modmode.py`，lower 组尾）

被导入模块与入口共用同一套 lower，只有 4 处差异（与 stage0 `Lowerer::run` 的 `opts_.is_entry` 分支同口径）：

| 差异 | 入口 | 被导入模块 |
|---|---|---|
| 顶层函数 | `__pa_main() -> int` | `__pa_init() -> None`（`const.none` 返回） |
| `__name__` 全局 | `"__main__"` | 模块运行时名 |
| lang_gaps 运行期门控 | 发 `pa_lang_gaps_enable` | 不发（进程级开关） |
| 出口清理 | `release_slots` + `vt_shutdown`/`release_globals`/`gc_shutdown`/`rc_shutdown` | 只 `release_slots`（模块初始化后进程继续） |

类限定名/类 id（`Cls.qual`、`isinstance` 的 `fnv1a64(qual)`）改用 `mod_runtime_name()`；
`lower_import`/`lower_mod`/`lower_pymodimp` 的「模块顶层作用域」判定由写死 `f.label == "__pa_main"`
改为 `mod_is_toplevel_label(f.label)`。

### 2.3 asm 侧（新增 `asm_mod.py`，asm 组尾）

- 入口 `main` 包装器从 `asm.py` 尾段**原样移入** `asm_emit_main`（canonical 572 逐字节不变；
  只把 `ENTRY_SYM` 换成 `mod_sym()`），并给非入口模块补 `asm_emit_module_init`：
  `pyadamas$<mod>$v$0$init` 包装器 = 登记本模块字面量/类元数据/调试表 → **尾跳** `__pa_init`
  （stage0 `codegen.cpp` 非入口分支；进程级初始化只在入口 `main`）。
- `.bss` 的 `pyadamas$<mod>$v$0$ready` 一次性标志；`__pa_init` 序言 `pa_gc_add_roots(roots, n)`
  （stage0 `backend/block.cpp`：`!is_entry && fi == entry`）。
- 类导出：非入口模块导出 `$vt$<Cls>` / `$ms$<Cls>$<slot>` / `$os$<Cls>`（`.globl`+`.hidden`+`.set`
  指到本文件 `.LvtN`/`.LfN`；同名类只导出最后一份绑定，同 stage0 `export_cls`）。`$n$<Cls>`
  ctor 全局经 `global_sym` 自动带模块前缀。多个模块都可能有 `__del__` 类：非入口的
  `pa_has_del_classes` 改发 `.weak`（避免重复符号；强定义仍优先）。
- `asm_analysis.global_sym` / `asm.py` 的 roots / 类限定名按 `MOD_SYM`/`MOD_NAME` 取符号；
  `asm_func.fn_name` 的 `f.idx==0` 返回 `__pa_init`（模块模式）。

### 2.4 驱动（新增 `pc_mod.py`，pc 组；pc_cli 接入）

1. **发现**：入口 `.s` 扫 `pyadamas$<enc>$v$0$`，`mangle_component` 逆解码得模块名（去重、排除
   `__entry__`/自身）。
2. **解析**：`CLI_MOD_TABLE`（= `src/driver/modules.cpp` kModuleTable 里**登记了源文件**的 56 条，
   `--check-table` 校验不漂移）+ 用户文件搜索（导入方目录/逐级包 `__init__.py` → stdlib 表；
   `os.path.realpath` 规范化）。
3. **编译**：`compile_canonical(src, out, stats)` 前 `mod_pending_set(name)`，由
   `compile_canonical` 入口的 `mod_canon_begin()` 切模块模式（**入口单文件路径不改签名、不改主路径**）；
   `.s` → `cli_assemble` → `.o`。
4. **缓存**：`$PYADAMAS_MODCACHE` → `$PYADAMAS_CACHE_DIR/selfhost-modcache` →
   `$TMPDIR/pyadamas-sh-modcache`；键 = 模块名 + 编译器指纹（`argv[0]` 大小/mtime/版本）+ **源文本
   FNV-1a 内容哈希**（C++ 侧用内容摘要；mtime 不可信 → 只在编译器身份用 stat）。写缓存先 `.s` 后
   `.o`（读侧要求两者都在；`rename` 原子，并发写同内容无害）。
5. **递归**：模块自己的 `.s` 继续取模块符号（导入方目录 = 模块所在目录）；模块数上限 256
   （循环/误判保险丝）。**链接**：`cli_link` 改为对象列表（入口 `.o` + 所有模块 `.o` + `rt.o`）。
6. **fail-closed**：找不到源码 / 前端拒绝模块 / 链过大 → **rc=3**（回退 C++ stage0 的显式信号，
   带模块名与原因）；汇编等过程失败 → rc=1。`check` 也过一遍模块闭包（可编译性判定不静默）。

### 2.5 拆分契约同步

`tools/selfhost_manifest.py`：asm 组 +`asm_mod.py`（尾部）、lower 组 +`lower_modmode.py`（尾部）、
pc 组 +`pc_mod.py`（pc_cli 之后、pc_native 之前）。`tools/selfhost_split_check.py`：GROUPS parts
+3 段、POST_SPLIT_EDITS 三个组 rebuilt sha 重登记。每段 <=1200 行（`asm_emit.py` 曾因 gen_return
兜底超限，压缩注释回 1198 行）。

## 3. 验收（本树实跑）

口径：worktree 根、`TMPDIR=build/r73-modules/tmp`、stage0 = 本树 Release 构建、seed =
`tools/selfhost_seed.sh`（stage0 -O2 编 L5）。

| 项 | 结果 |
|---|---|
| `selfhost_module_e2e.py`（R72 的 98 例链接失败） | **parity_ok=25**（build 成功 + stdout+rc 与 stage0 一致）、divergence=1、unsupported=72、process_fail=0；cold ~5.4s / 热 ~1.7s（jobs=8，模块 .o 缓存） |
| canonical 572（IR+asm 逐字节） | **pass=572 fail=0 ir_ok=572**（674,953 行 asm） |
| `selfhost_cli_e2e.py`（R72 CLI 验收） | **OK**：accepted_pass=24/20、meta 6/6、rejected 3/3、fails=0；divergences=1（139_class_decorator，已知 canonical 债）；模块链用例不再一律 skip（不支持时才 skipped_module） |
| `selfhost_split_check.py` | OK（6 组逆变换逐字节 + 顺序契约 + 行限；POST_SPLIT_EDITS sha 同步） |
| fixedpoint | 见 §4 |
| 模块 `.s` 与 stage0 模块 `.s` 对拍（contract env） | `stat`/`codecs` **逐字节相同**；含类体 docstring 的模块（textwrap 等）只差字符串池条目（见 §5.3） |

25 例（原链接失败 → 自举 build+run 与 stage0 一致）：
`106_textwrap 163_stdlib_typing 167_stdlib_glob 170_stdlib_textwrap_wrapper 185_fnmatch
196_guarded_vcall 470_textwrap_opt_semantics 471_heapq_typed_semantics 474_textwrap_edge_cases
537_codecs_accept 539_fnmatch_accept 540_glob_accept 541_heapq_accept 542_bisect_accept
544_typing_accept 546_stat_accept 549_shlex_accept any_callback_float_ret assert_narrow_scope
dynamic_print_values fnmatch_anchor heapq_cross_module_sort shlex_quote_roundtrip
unknown_int_precision unknown_zero_sort`。

## 4. fixedpoint

`PYADAMAS_BIN=<本树 stage0> CHECKALL_FIXEDPOINT_FRESH=1 bash tools/checkall.sh --fixedpoint`：
**PASS**（238.9s）：P1==P2 = 5,605,396 行逐字节相同；stage2==stage3；行为等价 16/16（diff=0、
asm_diff=0）。即自举编译器源码改动后 stage2 固定点不回归。

## 5. 负结论 / 剩余模块面

### 5.1 72 例仍 rc=3：卡在**模块源码本身**被自举前端拒绝（不是模块链接链）

按首错聚合：`annotation Name(file)` 15（csv/configparser/tempfile 的 `file` 注解）、
`unary not on unknown` 6（itertools 扩展源）、`class StringIO/PrettyPrinter/LifoQueue/
StreamHandler/WeakSet/SpecialFileError is never constructed（need_class_obj 未建模）`、
`call to unknown function __pa_b64encode`（base64）、`float() on unknown`（statistics）、
`implicit field MD5.data/HMAC.key_bytes = []` 类型洞（hashlib/hmac）、`str() on UUID`、
`isinstance target set`（copy）、`statement leaf CImport zlib`（gzip/zlib）、
`tuple unpack arity mismatch`（urllib.parse）、`import random member getrandbits`（secrets）等。
这些是 R73 前就存在的**前端子集缺口**（模块源码比 tests/run 语料更难），补它们属于下一轮
（每项对应一条 selfhost lower/typecheck 能力，不是模块链设计问题）。纯模块链本身的失败面 = 0
（25 例全链通过；72 例都停在模块源码编译）。

### 5.2 1 例 build 成功但输出不一致：unknown 容器里的 float 装箱（canonical 既有债）

`202_return_type_holes.py`（`from typing import Any` + `list[unknown]` 里放 float，
`print(make_nested()["values"][0] * 2)`）自举产物打印 double 位模式（`9216616637413720064`）
而不是 `2.5`。这是 R73 前就存在的 canonical 语义债（`unknown` 元素域 float 装箱），只是
此前该用例因缺 typing 模块符号**不可链接**、从未进入行为对拍；模块链把它暴露成 divergence。
与模块编译链无关（模块 .o 只提供 typing 的常量/函数）。

### 5.3 模块 `.s` 非逐字节：类体/方法 docstring 的字符串池

对同一模块源码，自举模块模式 `.s` 与 stage0 `build -O0`（contract env）的模块 `.s`：
`stat`/`codecs` 逐字节相同；`textwrap`/`glob` 等含**类体/方法 docstring** 的模块，自举 lower 会把
独立字符串表达式（docstring）intern 进字符串池，stage0 丢弃 → 池多 1 条后所有 `.LstrN` 编号后移，
文本 diff 很大但**只是未使用字面量**（行为由 e2e 对拍保证）。入口文件同形态（模块顶层 docstring）
两端口径一致（已用最小例验证），所以这不是 canonical 契约回归；模块 `.s` 本来也不做字节契约。

### 5.4 缓存键/环境边界

- 模块 .o 缓存用**编译器二进制大小/mtime**做身份（不是内容摘要）：拷贝/重建后 mtime 变即失效；
  跨机器共享缓存目录需清空或改用 `$PYADAMAS_MODCACHE` 隔离。
- 模块布局（NativePython 扩展源 `itertools.py`/`functools.py`）按同一张表编译；本轮目标用例里
  itertools 扩展源被前端拒绝（5.1），未验证「原生 + 扩展」混合模块的链接面。
- 相对导入/包：解析按导入方目录 + `__init__.py` 逐级包根（与 C++ `resolve_module_path` 同口径的
  最小版）；`from . import x` 的完整名重写在 lower 已有（本轮未遇到包内模块用例）。

## 6. 复现

```bash
# 构建 stage0（worktree）
cmake -S . -B build/r73-modules -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/r73-modules -j8
# seed（stage0 -O2 编 L5）
TMPDIR=$PWD/build/r73-modules/tmp bash tools/selfhost_seed.sh \
    --stage0 build/r73-modules/pyadamas --rt-o build/r73-modules/rt.o --out build/r73-modules/seed
# 模块链验收（98 例链接失败 -> build+run vs stage0；--check-table 防模块表漂移）
python3 tools/selfhost_module_e2e.py --seed build/r73-modules/seed/seed \
    --stage0 build/r73-modules/pyadamas --from-matrix build/r72-fallback/matrix.json \
    --min-pass 20 --check-table
# canonical 572 不回归
bash tools/selfhost_asm_diff.sh build/r73-modules/pyadamas --canonical --run-sample 5
```
