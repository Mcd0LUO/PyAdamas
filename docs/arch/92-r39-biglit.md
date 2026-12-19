# 92 — R39 biglit：big 常量/算术打通，stage1 L2/L3 被 pa_compiler 接受（L3 tokens 739/739 + ast 734/734）（2026-12-11）

> 状态：R39（goal round 11）并行子代理 biglit；分支 `p49-biglit`；基线 **master `23e82a91`**（merge p49-split1，asm 4 段/lower 3 段拆分之后；开工时 master 还是 `6747e514`，split1 合入后本分支已 rebase 到新拆分布局）。
> 本轮只改 `selfhost/{lower_base,lower_expr,lower_stmt,asm_parse,asm_emit,asm,pa_compiler}.py` + `tools/selfhost_splice.py` + `tests/selfhost/asm_cases/big_*.py` + 本文档：**未构建 C++ 编译器**（stage0 一律主仓库 `build/lead/pyadamas`）、未改 `src/`/`runtime/`/`backend/`/`opt/`、未 push。
> 复现：`bash tools/selfhost_stage1_frontend.sh --stage0 build/lead/pyadamas`（全语料，~55s）；`bash tools/selfhost_asm_diff.sh build/lead/pyadamas tests/selfhost/asm_cases --canonical`（316 例，~2min）。

## 0. 结论（先看这个）

| 口径 | 结果 | 证据 |
|---|---|---|
| **stage1 L2_frontend 接受** | **是**（canonical ACCEPT） | harness §4；`accepted=4/5` |
| **stage1 L3_full 接受** | **是**（canonical ACCEPT） | harness §4 |
| L2 ast 对拍 | **734/734**（vs baseline 与 vs stage0 均 0 bad） | report.md §4.2 |
| **L3 tokens 对拍** | **739/739**（vs baseline 与 vs stage0 均 0 bad） | report.md §4.3 |
| **L3 ast 对拍** | **734/734**（vs baseline 与 vs stage0 均 0 bad） | report.md §4.3 |
| stage1-frontend（L3 口径，本轮目标） | **达成**（L3 被接受 + 两个语义模式里程碑均达成） | 同上 |
| stage1-frontend（harness 新 5 层口径 = L4_typecheck） | 否：L4 首错 `unsupported: method call .split`（typecheck.py 层能力，**不在 big 轨 scope**） | report.md §4/§6b |
| canonical（IR+asm 逐字节 + 运行等价） | **316/316**（309 既有 + 7 新 big 例；0 回归） | `selfhost lower canonical: pass=316 fail=0 ir_ok=316 runtime_ok=316 total_asm_lines=337275` |
| `big constant literal` 墙 | 已拆（const.big/.Lbig 池/大数 limb/pa_big_* 全链） | 本文件 §2/§3 |

一句话：`unsupported: big constant literal` 清掉后，L2/L3 继续推进并**全语料被接受**；harness 的 L3 里程碑自动跑出 739/739 tokens + 734/734 ast。harness 顶层 `stage1-frontend` 标志在 R39 tcprep 合入后改为以新增的 L4_typecheck 层为准，L4 缺 `str.split`（另一条链），本轮未越界。

## 1. big 在 stage0 IR/asm 的形态（探针实测）

用 stage0 `ir -O0` / `asm -O0` 探针（固定 selfhost 简化开关）反推，逐字节契约如下：

| 形态 | stage0 IR/asm | 备注 |
|---|---|---|
| 大整数字面量 | `%6 = const.big #0  ; big @1` | IR dump **不**打印 big 池（只有 `string #N`），池只在 .s 里 |
| big 池 | `.data.rel.ro` 中 strings 之后：`.align 8` / 2×`.quad 0`(next/prev) / `.long 0x80000000`(rc 永生) / `.long 32+4n`(size) / `.long 9`(kind BIGINT) / `.long 0`(young) / `.LbigK:` / `.quad nd` / 每个 limb `.long <uint32 小端>` | `nd` 带符号 limb 数（负数为负号）；`nd`/limb 由十进制串在编译期 Horner 算出（`src/backend/big.cpp`） |
| 登记表 | `.Lstrtab` 先 `.Lstr` 后 `.Lbig`；入口 `pa_register_literals(.Lstrtab, len(strings)+len(bigs))` | 空模块才补 `.quad 0` |
| 负字面量 | 走 `const.big <正>` + `call.rt pa_big_neg`（**不是**单个负池项；仅当 fold 精确值超 i128 时 C++ desugar 才直接发负十进制） | 探针：局部 `x: big = -5` → `const.big #5(5)` + `pa_big_neg` |
| 算术 | `pa_big_add/sub/mul/floordiv/mod/pow/and/or/xor/lshift/rshift`（int 侧先 `pa_big_from_i64` + `pa_rc_temp`）；`/` → `pa_big_truediv`（float）；一元 `-`/`~` → `pa_big_neg/not` | 两侧先求值，再按 AST 类型逐个加宽 |
| 比较 | big/big、big/int：`pa_big_cmp(a,b)` → int + `cmp.<op> %cv, 0`；big/float：`pa_big_cmp_f64` + NaN 判定（序比较再 `cmp.ne %cv, -2` + `bin.and`） | int 侧加宽同上 |
| 转换 | int→big `pa_big_from_i64`；u64→big `pa_big_from_u64`；float→big `pa_big_from_f64`；big→int `pa_big_to_i64`；big→float `pa_big_to_f64`；big→str `pa_big_str`；真值 `pa_big_truth` | 新 big 堆值都进临时栈（fresh） |
| print | `pa_big_str` + `pa_rc_temp` + `pa_print_str` | |
| 类字段 big | 8 字节堆指针；dtor/gcrel 与 str 同口径；`field.get/set` 走 movq | |
| 入口开关 | 含 big 的模块 stage0 触发 `needs_dynamic_big` → `needs_unknown_index=true` → **不发** `pa_disable_unknown_index` | asm 侧必须同判据 |

## 2. 实现（selfhost 侧）

### 2.1 lower（lower_base/lower_expr/lower_stmt）

- **big 池**：`IrMod.bigs` + `intern_big` 去重（首次使用序，与 stage0 `intern_big` 一致）；IR dump 不打印池，`lower_module_ir` 末尾把池写进进程级 `BIG_POOL`，由 canonical 驱动 `lower_big_pool()` 交给 asm（asm 无法从 IR 文本恢复十进制串）。
- **十进制归一化**：`big_norm_dec` 处理 `-` 号、`_`、`0x/0o/0b` 前缀、尾部 `u64`（十六/八/二进制→十进制用字符串长乘，不依赖 i64）。
- **类型面**：`arith_ty`（big 参与 → big；`/` 恒 float）、`is_num_ty` 不动而显式拦截、`expr_type` 的 BinOp/UnaryOp/int() 分支、`coerce` 的 big 进出（big→int/float/str/bool；int/bool/u64/float→big）、类指针间 coerce 无指令（见 §3）。
- **发射**：`const.big`、`pa_big_*` 算术/比较/转换/print/真值；big 与 float 混比按 stage0 的 NaN 逻辑。
- **typed literal（关键逐字节差异）**：stage0 对「目标类型 big 的字面量」有三套形态，已分别复刻：
  1. `AnnAssign big`：stage0 语法层 desugar 先折叠（`x: big = 0/1/-5` → `Constant(big …)`，负数是 `Const(big 正)+UnaryOp(-)`）→ `gen_big_ann_value`；
  2. 调用实参/构造实参/字段赋值/return：typecheck `accept_literal_into` 只给**节点**定型（一元 `-5` 的操作数仍是 int）→ `gen_big_value`（`const.int` + `pa_big_from_i64` + `pa_big_neg`）；
  3. big 上下文里的 **u64 大字面量**：typecheck 改写为 `CK::Big`（按无符号十进制）→ `gen_big_value`/binop/compare 的 `is_u64_const_leaf` 分支。
- **big 变量**：槽/形参/返回/全局都是堆类型，沿用既有 RC 记账（retain/take/cleanup 逐字节对齐）。

### 2.2 asm（asm_parse/asm_emit/asm）

- `Module.bigs` + `Module.global_tys`（IR global 行的类型，用于 big 判定）；`parse_inst` 支持 `const.big #K`。
- `gen_const_big`：`leaq .LbigK(%rip), %rax` + move（与 `backend/big.cpp` 同）；IR 模式（无池）**fail-closed**。
- `emit_module`：strings 之后按 stage0 布局发射 `.Lbig` 池（`big_limbs` 编译期十进制→uint32 limb）；`.Lstrtab` 先 str 后 big；`pa_register_literals` 计数含 big；`module_has_big` 时不发 `pa_disable_unknown_index`。
- `GENERIC_RTS` 增加 `pa_big_*`；`pa_big_from_f64` / `pa_big_cmp_f64` 的 f64 实参走 `%xmm0` 特例（对应 stage0 `gen_rt_f1` / `gen_rt_i1f1`）。
- `field_heap_of` 认识 `big`（8 字节堆指针，dtor/gcrel 位图与 str 同）。
- `pa_compiler.compile_canonical`：`m.bigs = lower_big_pool()`（唯一新增跨模块接线）。

## 3. stage1 分层首错推进（本轮拆掉的墙）

全语料 `bash tools/selfhost_stage1_frontend.sh --stage0 build/lead/pyadamas`：

1. L2/L3 = `unsupported: big constant literal`（起点）
2. → **`unsupported: coerce Group -> Node @line …`**（desugar.py `has_lambda`/comprehension：同一局部变量 `g` 在多个分支里迭代 `list[Group]` / `list[Node]`）。
   修法：① 类指针之间 coerce 是**无指令**的（ABI 都是 8 字节堆指针；stage0 lower 对这类交叉赋值直接 store）；② `gen_for_seq/gen_for_dict` 在生成循环体前把循环变量在 env 里设为**本轮元素类型**（stage0 typecheck 的流敏感窄化），属性偏移因此按当前容器取。
3. → **L2/L3 ACCEPT**；钩子自动跑出 L2 ast 734/734、L3 tokens 739/739 + ast 734/734。
4. L4_typecheck 首错 `unsupported: method call .split` 属 typecheck.py 能力（另一条轨），本轮不做。

## 4. canonical 实测（本轮交付的回归口径）

```bash
bash tools/selfhost_asm_diff.sh build/lead/pyadamas tests/selfhost/asm_cases --canonical
# selfhost lower canonical: pass=316 fail=0 ir_ok=316 runtime_ok=316 total_asm_lines=337275
```

新例 7 个（`tests/selfhost/asm_cases/`，全部 IR+asm 逐字节 + CPython stdout 等价）：
`big_literal`（全局 big 字面量/typed literal）、`big_arith`（+ - * // % ** & | ^ << >> 负/按位取反/真除/int 混用）、`big_compare`（big/big、big/int、big/float 含 inf）、`big_convert`（str/float/int/print）、`big_func`（big 形参/返回/while 循环累乘）、`big_class`（big 类字段/构造/方法）、`big_loop`（big 真值/not/与 u64 大字面量比较/递减）。

## 5. 复现与工件

```bash
# 全语料 stage1（本轮主验收；~55s）
bash tools/selfhost_stage1_frontend.sh --stage0 build/lead/pyadamas --work /tmp/biglit_full
# 报告：/tmp/biglit_full/report.md（L2/L3 钩子表 + L3 739/734）
# canonical 全链
bash tools/selfhost_asm_diff.sh build/lead/pyadamas tests/selfhost/asm_cases --canonical
```

## 6. harness 修复（split1 遗留）

master `23e82a91` 合入 split1（selfhost 巨型文件拆分）后，`tools/selfhost_splice.py::build_pa_compiler` 仍拼 `selfhost/asm.py`/`selfhost/lower.py`（已不存在）→ **stage1 harness 在新 master 上直接 FileNotFoundError**。
本分支按 split 契约改为显式文件列表：`parser.py` → `asm_parse/-_analysis/-_emit` → `asm.py`(切 main) → `lower_base/-_expr/-_stmt` → `pa_compiler.py`（与 `tools/selfhost_asm_diff.sh` 的拼合顺序一致）。这是跑通 stage1 验收的必要修复。

## 7. fail-closed 边界（明确不做）

1. **asm IR 模式不支持 big**：`stage0 ir` 文本不含 big 池，`asm.py <ir> <src>` 遇到 `const.big` 直接 fail-closed（提示用 `--canonical`）。canonical 路径由 lower 进程内交池；T4 闸门只跑 canonical。
2. **big 的 desugar 折叠未在 pa_compiler 侧复刻**：canonical 输入不做语法层脱糖（既有事实），因此 `x: big = 2 ** 100` / `x: big = a - b` 这类「stage0 会先折成单个 `Constant(big …)`」的写法，pa_compiler 的 IR 与 stage0 不同（语义正确但非逐字节），**不能进 canonical**；canonical 新例只收「直写字面量 / 运行时变量运算」形态。
3. **big 的 unknown 域**（`AnyBigBinary`/tag 通道、`list[big]`、big | None 等）未建模：fail-closed。
4. **big boolop**（`a and b` 结果 join 为 big）未建模：fail-closed（本轮 desugar.py 不需要）。
5. **f-string 里的 big**（`fmt_fn_for`）未建模：fail-closed（desugar.py 不需要）。
6. **跨类 `list[unknown]` 洞**（drain1 已记录）不变。

## 8. 校验范围（按 AGENTS §3/§4）

- 只改 `selfhost/*.py`（pa 自举源码）、`tools/selfhost_splice.py`、`tests/selfhost/asm_cases` 与本文档；**未动 `src/`/`runtime/`/`backend/`/`opt/`**。
- 未跑 ASan / difftest / checkall：不涉及 C++ 编译器与运行期 C；验收由 stage0 harness（全语料分层 + 钩子）+ canonical 316/316 覆盖。
- 未构建 C++ 编译器、未 push（按轮规则 stage0 由 lead 提供）。

## 9. 下一步

1. L4_typecheck 的 `method call .split`（`typecheck.py` 是本轮新合入的第 5 层，属 tcprep 链）；补上后 harness 顶层 `stage1-frontend` 标志即可转绿。
2. 可选：让 pa_compiler canonical 也做语法层 desugar 折叠（大改），以把 `x: big = 2 ** 100` 类形态纳入逐字节；或维持现状（文档 §7.2）。
3. 可选：big 的 unknown 域/tag 通道、`list[big]`、big boolop、f-string big（按语料需求）。
