# 91 — R39 drain1：隐式字段空 list 类型洞回填 + L1 前端首错推进到 asm std::sort 墙（2026-12-11）

> 状态：R39（goal round 11）并行子代理 drain1；分支 `p49-drain1`；基线 master `60eab05f`（R38 已合并）。
> 本轮只改 `selfhost/{lower,asm}.py` + `tests/selfhost/asm_cases/` + 文档：**未构建 C++ 编译器**、未改 `src/`/`runtime/`/`backend/`/`opt/`。
> 复现：stage0 = 主仓库 `build/lead/pyadamas`（0.952，唯一构建者）；`pa_compiler` 由 stage0 `build -O2` 现场拼接编译。

## 0. 结论（先看这个）

| 口径 | 结果 |
|---|---|
| canonical（自举 IR+asm 逐字节 + 运行等价） | **302/302**（R38 的 291 + 本轮 11 例；320,015 行 asm；0 diff / runtime 302 ok） |
| R38 291 例零回归 | 是：R38 的 291 例全部仍 IR+asm 逐字节（见 §4） |
| stage1 L1 首错 | `implicit field Node.exc_types = []` → **asm.py: std::sort depth exhausted**（lowering 已全过，只剩 asm 发射墙；§3） |
| stage1 L2 首错 | `implicit field Node.exc_types = []` → `big constant literal`（desugar.py big 折叠，§3） |
| stage1 L3 首错 | 仍 `call to unknown function cast_i64`（L0/lexer 墙，属另一路；本轮未动） |
| 接受层数 | 仍 0/4（L1 已推进到最后一道 asm 发射墙） |

**选型：a) 类型洞回填**（未采用 b 的源码显式注解）。理由：`self.x = []` 隐式字段是 pa 合法程序形态，
stage0 typecheck 用 list[fresh_hole] + 使用点填洞 + R31 hint 迭代支持它；在 pa_compiler 侧补同一能力才是
「真 stage1-frontend」路线，源码注解只是把缺口藏起来、也会挡住后续 fixpoint 自举（自举源码本身会再遇到该形态）。

## 1. 实现：隐式字段空 list 类型洞回填（selfhost/lower.py）

原实现（R38 G21）在 `imp_rhs_ty` 对 `self.x = []` 直接 `unsup(... 类型洞需使用点回填，未建模)`。本轮改成两阶段：

1. **准备**（`imp_scan_class`）：写点证据扫描与旧逻辑相同；`self.x = []` 的 `imp_rhs_ty` 返回 `""`（洞标记），
   `imp_add_write` 允许 `""` 与具体写点共存（`[]` 与 `[v]` 混合写点取具体 `list[T]` 类型，stage0 join 口径）。
   每类把 `imp_names/imp_tys/imp_hint/imp_seq` 暂存在 `Cls` 上，不再立即定稿布局。
2. **回填**（`imp_infer_holes`）：对每个洞字段，扫**全模块使用点**找元素类型证据：
   - 扫描范围：所有类的方法体 + 模块级函数体 + 模块顶层语句（`top=1` 时跳过 FUNCDEF/CLASSDEF 体，另行扫描）；
   - 维护局部名类型表（形参/AnnAssign 注解/赋值推断；类型不一致或推不出 → 记未知，后续证据不采信）；
   - 找 `X.<f>.append(e)`（receiver 的静态类型 = 声明类），`e` 的类型即元素类型证据；
   - 证据唯一 → `list[T]`（`imp_ty_ok` 校验），hint=1（stage0 R31 hint 可跨轮定型的字段按字典序预建）；
   - 无证据 / 证据不一致（多态）/ 元素类型不支持 / 空 list() → **fail-closed**（错误信息分别是「类型洞无使用点证据」/「类型洞多态」）。
3. **定稿**（`imp_layout_class`）：布局 = 显式字段 → 可定型隐式字段（字典序）→ 不可定型（首写序），与 R38 相同，只是洞字段现已定型。

**类上下文口径（重要）**：stage0 的 typecheck 对「声明类之外的读」用 `clone_holey` 隔离洞（`src/typecheck/expr_attr.cpp`），
所以 `n.exc_types.append(e)`（在 Parser 类方法里、n: Node）填的是**克隆**，`Node.exc_types` 字段最终是
`list[unknown]`、且不可定型（首写序）；而同类内 `self.x.append(e)` 直接填字段洞 → `list[T]` 且可定型。
本实现按「语义正确」处理跨类形态（回填 `list[T]`），**不与 stage0 逐字节**（见 §6 风险）；canonical 新例只收同类形态。

## 2. 其它新增能力（同一 milestone 链路补齐）

| 能力 | 位置 | IR 形态（与 stage0 -O0 逐字节） | canonical 例 |
|---|---|---|---|
| `list(str)` / `list(list[T])` | lower.py gen_call + expr_type；asm.py GENERIC_RTS 加 `pa_str_to_list/pa_list_copy/pa_list_new` | `call.rt pa_str_to_list` / `pa_list_copy` + push_temp | `list_str_conv`、`list_copy` |
| `len_bytes(str/bytes)` | lower.py + asm.py `pa_len_bytes` | `call.rt pa_len_bytes` → int | 仅 IR/asm 对拍（CPython 无 len_bytes，不进 canonical） |
| `int(str)` | lower.py + asm.py `pa_str_to_i64` | `pa_str_to_i64(s, 10)` → int | `int_str_parse` |
| `float(str)` | lower.py + asm.py `pa_str_to_f64` | `pa_str_to_f64(s)` → float（xmm0） | `float_str_parse` |
| `str(int/bool)` | lower.py（IR `convert ; str`，与 stage0 逐字节）+ asm.py 朴素 `pa_str_from_i64/bool` | IR 逐字节；**asm 未复刻 <10 驻留表快路径**（§6 TODO） | 不进 canonical（asm 非逐字节） |
| 空 list 字面量作实参按形参定型 | lower.py：类方法调用 / 顶层函数调用 / 构造实参三处设 `m.expect = 形参类型` | 与 stage0 typed_literal 同形态（`list.new{} ; list[T]`） | `method_empty_list_arg` |
| float 类字段 asm 元数据 | asm.py `field_heap_of`：float 视为 8 字节标量 | field.get/set 用 movq 原始位模式（stage0 -O0 同） | （被 L1 触发，无独立例） |

## 3. stage1 分层首错推进（实跑 `bash tools/selfhost_stage1_frontend.sh --corpus-limit 20 --work /tmp/d1sN`）

L1_parser 首错序列（每步都已实现并前进）：

1. `implicit field Node.exc_types = [] (类型洞需使用点回填，未建模)` —— 本轮起点
2. `call to unknown function list`（parser.py:305/340 `list(raw)`/`list(src)`）
3. `call to unknown function len_bytes`（parser.py:301/338）
4. `int() on str`（parser.py:596/677 `int(decstr)`）
5. `float() on str`（parser.py:653/656）
6. `method argument type mismatch: parse_funcdef`（`self.parse_funcdef([], False)` 空 list 实参）
7. `str() on int`（parser.py:2305 `str(t.ival)` 等；EXCEPT 处理器 2955/2958 的 `str(e)`）
8. `coerce list[int] -> list[Node] @line 2469`（`add_group(n, 'unpack:', [])` 顶层函数空 list 实参；调试期把行号加进 coerce 报错，保留）
9. `asm.py: error: class field type not modeled: float`（Tok.fval: float）
10. **`asm.py: error: std::sort depth exhausted (ranges too adversarial)`（当前墙）**

L2_frontend：exc_types 清掉后一路到 `big constant literal`（desugar.py 的 big 常量折叠，P0 另一能力）。
L3_full：lexer 先编，仍停在 `call to unknown function cast_i64`（L0 层，另一路）。

## 4. canonical 实测（本轮交付的回归口径）

```bash
bash tools/selfhost_asm_diff.sh build/lead/pyadamas tests/selfhost/asm_cases --canonical
# selfhost lower canonical: pass=302 fail=0 ir_ok=302 runtime_ok=302 total_asm_lines=320015
```

新例 11 个（均在 `tests/selfhost/asm_cases/`，全部 IR+asm 逐字节 + CPython stdout 等价）：
`implicit_hole_int/str/class/two_fields/selfread/loop`（隐式字段空 list 洞的 6 种形态：int/str/类元素、
双洞字段字典序布局、洞字段读下标、while 里 append）、`list_str_conv`、`list_copy`、`int_str_parse`、
`float_str_parse`、`method_empty_list_arg`。

## 5. 复现与工件

```bash
# pa_compiler（拼接后 17850 行）由 stage0 现场编译；harness 自带
bash tools/selfhost_stage1_frontend.sh --corpus-limit 20 --work /tmp/d1sN
# 单例 IR/asm/运行三重对拍（脚本本轮新增在 /tmp，未入库）
#   stage0 ir -O0 + asm -O0（十个固定简化开关） vs pa_compiler --mode=canonical + cc/run
```

## 6. 负结论 / 风险 / 未验证

**负结论 / 已记录不做：**
1. **跨类使用点的洞不按 stage0 的 `list[unknown]` 建模**：语义正确（自编自跑一致），但 IR/asm 与 stage0 不同，**不能进 canonical**。
   要逐字节需要 pa_compiler 类型系统引入 unknown 元素域（append kind=1 保守 retain、dtor/gcrel 未知口径），成本大于收益，本轮判负。
2. **空实参 `list()` fail-closed**：stage0 的类型是 `list[unknown]`（kind=3，typecheck 不给 pending 标注），本子集无 unknown 类型，直接拒。
3. **`str(int)` asm 未逐字节**：stage0 -O0 有 `pa_char_tab` <10 驻留表内联快路径（PYADAMAS_I2S_RANGE），本轮只发朴素
   `pa_str_from_i64/bool`；IR 已逐字节，语义等价（已用 CPython 对拍），故不进 canonical。TODO(R40) 复刻快路径后补例。
4. **`std::sort` 复刻墙（L1 当前墙）**：asm.py 的 libstdc++ introsort 精确复刻在 L1（2960 行）的 range 列表上
   触发深度上限 fail-closed。需对比 stage0 的 `std::sort` 输入（ranges 起始/长度/比较器与深度预算），修 emulation 或放宽上限；
   **不能简单放宽**（相等键顺序会影响 .loc/.Ldbg 行表布局，必须精确复刻）。

**风险：**
- 类型洞回填是**单遍静态近似**，不是 stage0 的 8 轮 hint 定点；对「写点/使用点分布复杂」的程序可能与 stage0 定型结果不同。
  已用 fail-closed 兜底（多态/无证据拒），但仍存在「语义自洽、与 stage0 IR 不同」的窗口：只影响 canonical 外的程序，
  canonical 新例逐字节已覆盖 6 种形态。
- 使用点扫描会额外扫方法体；对含洞字段的模块 +~10% pa_compiler 编译时间（未精确测，L1 全流程仍 <0.4s）。

**未验证（按 AGENTS §3/§4 判定不需要，但记录）：**
- 未跑 ASan / difftest / checkall：本轮只改 `selfhost/*.py`（pa 自举源码）与 `tests/selfhost/asm_cases`，未动 `src/`/`runtime/`/`backend/`/`opt/`；
  pa_compiler 的验收由 canonical 302/302（IR+asm 逐字节 + 运行等价）与 stage1 harness 覆盖。
- 未构建 C++ 编译器（按轮规则，stage0 由 lead 提供）；L0 `cast_i64` 与 L2 big 常量不在本子代理 scope。

## 7. 下一步（R40 TODO）

1. 修 `asm.py` 的 std::sort 复刻（L1 最后一道墙）→ L1 canonical 接受 → stage1 钩子跑 ast_raw 全语料 739。
2. L1 接受后按同样方式 drain L2（big 常量折叠）与 L3（cast_i64 属 L0）。
3. 可选：复刻 `str(int)` <10 驻留表快路径 + 补 canonical 例；跨类洞的 `list[unknown]` 精确建模（低优先）。

