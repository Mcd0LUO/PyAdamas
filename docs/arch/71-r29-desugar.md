# R29 自举前端第三步：pa 重写脱糖遍（desugar）

> 分支 `p37-desugar`，基线 `8cdd999d`（R28）。日期 2026-12-11。
> 结论：`tools/selfhost_ast_diff.sh`（frontend 入口）**725/730 = 99.3% 逐字节**，
> parser/desugar-scope 差异 **0**；剩余 5 个全部是 dataclass 展开（typecheck 期改写）。

## 1. 目标与基线

R28 的 `selfhost/parser.py`（pa 写的词法+语法）只做裸解析：与 stage0 裸解析 730/730，
但对 `pyadamas ast`（stage0 dump 前会先 `desugar_lambdas`，随后整套 typecheck）只有
677/730（92.7%）；剩余 53 个差异全部来自 dump 前的 AST 改写。

本轮把 `src/syntax/desugar.cpp`（1179 行）+ `desugar_scan.cpp` +
`desugar_lambda_annot.cpp` + `desugar_fold.h` 的 AST 改写移植为 `selfhost/desugar.py`
（1504 行 pa），并新增 `selfhost/frontend.py` 作为「词法/语法+脱糖+dump」入口，
把 ast 对拍推到只剩 typecheck 边界。

## 2. 实现结构

- 复用 parser.py 的通用 `Node`/`Group` 表示，不引入第二套 AST：脱糖按 `head` 前缀
  （`node_class`）识别语义节点，节点原地改写（`copy_node` 覆盖字段），语句级 `pre`
  列表按 C++ 的「合成函数插到语句之前」顺序拼回 body。
- parser.py 增补脱糖需要而 dump 不需要的结构：`ArgRec`（posonly/args/vararg/kwonly/
  kwarg + 默认值 AST + 注解 AST）、`Node.dec_exprs`（类装饰器）、`Node.imp_names`
  （Import/ImportFrom/Global/Nonlocal 绑定名，供 `body_binds` 用）。**parser.py 单独
  输出与 R28 逐字节相同（735/735），零回归。**
- `frontend.py` 通过 pa 的本地模块 `import` 组合 parser/desugar（parser.py 的 `main`
  用 `if __name__ == "__main__"` 收口，仍可单独构建/运行）。

移植清单（与 C++ 一一对应）：

| C++ | pa | 说明 |
|---|---|---|
| `desugar_expr` 全表达式分派 | `Desugarer.desugar_expr` | 23 种表达式节点，遍历顺序与 C++ 相同（Dict 先所有 key 再所有 value 等细节一致） |
| `desugar_stmt` | `Desugarer.desugar_stmt` | 语句级 `class_body` 开关、`pre` 合成函数插入 |
| `desugar_lambda` | `desugar_lambda` | `__pyadamas$lambda_N`；形参标注推断挂 `:<annot>` |
| `desugar_genexpr` / `parse_range` / `range_iter` | 同名 | `__pyadamas$gen_N`、range 快路径、async 生成器 |
| `has_lambda` / `any_async_gen` / `as_ctor_genexp` | 同名 | 推导式改 `list()/set()/dict()`+genexp |
| map/filter 改写 | `desugar_call` 尾部 | `__pyadamas$map_arg_N` 临时名 |
| slice 折叠 / None 端点 | `desugar_subscript` / Slice 分支 | `xs[slice(a,b,c)]` → `Slice` |
| `class_body_lambda` | `class_body_lambda` | 类体 `f = lambda self, ...` → 方法 |
| 未知装饰器 → `f = deco(f)` | `unknown_decorators` | 已知名表 33 个，整栈未知才搬、反序 |
| `@global_enum` 别名 | `global_enum_aliases` | 类成员提升为模块级 Assign |
| `body_binds`/`stmt_binds`/`expr_binds`/`target_binds`/`args_bind`/`parse_range` | 同名全局函数 | map/filter/range/slice 的「用户绑定过就不改写」 |
| `desugar_annot::*` | `callable_param_clones`/`container_elem_annotation`/`callee_param_annotation` | 语法层期望类型推断 |
| `desugar_fold.h`（`__int128` 常量折叠） | `fold_int_const` + pa `big` | `x: big = 2**70` 精确折叠 |

## 3. 关键实现点

### 3.1 big 常量折叠用 pa 的 `big` 精确求值

C++ 用 `__int128` + `__builtin_*_overflow` 实现，pa 的 `int` 是 i64。这里改用 pa 的
任意精度 `big`：十进制字面量循环 `v = v*10 + digit` 解析；四则/整除/取模/幂/移位/
位运算直接算精确值，再用 `2**127-1` / `-2**128` 边界判定 C++ 的 `st=1`（装得下）
/ `st=2`（溢出，`**`/`<<` 且底数非负时附带十进制串）。Python 的 `//`/`%` 本来就是
向下取整/与除数同号，与 C++ 侧手写的修正一致；`& | ^` 在 i128 范围内与无限二补
表示结果相同，故直接取 `big` 结果。

### 3.2 dump 只显示结构，不显示位置；显示 `:<annot>` 的「有无」

AST dump 不含 line/col，因此脱糖只需复刻结构与顺序，不必搬位置信息。lambda 形参
标注推断同理只影响 `params:` 里 `:<annot>` 的有无：`callable_param_clones` 只判
「该类型表达式可否克隆」（Name/Attribute/Subscript/List/Tuple/Constant），可克隆
挂一个标记节点，不可克隆挂空节点；与 C++ 把 nullptr 赋给 `annotation` 后 dump
时判空的行为一致。

### 3.3 顺序一致性

`pre`（每条语句的合成函数列表）按遍历顺序收集；Dict 是「先全部 key 再全部 value」；
map/filter 改写发生在 Call 的 func→args→keywords 全部脱糖之后；类体用 `class_body`
标志跳过表达式脱糖但内层函数体仍按普通作用域脱糖；函数体内绑定过 `range` 时该层
生成器表达式退化为普通 iterable（`allow_range_` 进栈保存/恢复）。这些都与 C++ 逐行
对应，是 725/730 逐字节的关键。

## 4. 实测（2026-12-11，本机）

复现：`bash tools/selfhost_ast_diff.sh --stage0 /src/luo-proj/pyadamas/build/lead/pyadamas`
（frontend 入口；golden 缓存后整轮 ~15s）。

| 指标 | 结果 |
|---|---|
| `tests/run` stage0 ast 成功 730 文件，frontend 逐字节 | **725（99.3%）** |
| parser/desugar-scope 差异 | **0** |
| desugar-gap / parse-error | 0 / 0 |
| typecheck-gap | **5**（`351_dataclass`、`dataclass_asdict`、`dataclass_auto`、`dataclass_field_factory`、`dataclass_v3_frozen_const`） |
| parser.py 单独输出 vs R28 | 735/735 逐字节相同（零回归） |
| `--entry parser` 裸解析口径 | 677/730（与 R28 一致，非本轮目标） |
| CPython 3.14 顶层 157 文件（只冒烟） | 157/157 完成、输出非空、无崩溃 |
| 构建 frontend.py | ~10–30ms（热缓存，`-O1`） |
| 运行（每文件，逐进程，含启动） | frontend 9.66ms、parser 8.52ms、stage0 ast 4.58ms；脱糖相对裸解析 +13% |

剩余 5 个差异经抽样核对：gold 里多出的是 `__pa_dc` 合成方法（`__init__`/`__repr__`/
`__eq__` 等）+ 字段默认值处理，属 `src/typecheck/dataclass.cpp` 的展开，不在脱糖范围。

## 5. 边界与风险

- **dataclass 展开**：typecheck 期（~1k 行 C++），下一阶段（typecheck 自举）做；
  这是 ast 对拍最后的 5/730。
- **big 上下文 int 字面量升格**等 typecheck 改写：本轮语料未在 `ast` 输出上产生可见
  差异（typecheck 的 big 改写多发生在 build/lower 路径）；若后续出现，属 typecheck 范围。
- **parser.py 为 dump 而丢弃的片段**：class 关键字参数、try 的 else 体、except 类型
  表达式、match pattern/guard、assert msg、with `as` 目标。这些位置出现 lambda/生成器
  表达式时，C++ 会提升合成函数而 pa 不会；`tests/run` 725/730 已验证未触发。class
  装饰器本轮已补存（`dec_exprs`）。
- 错误恢复与非法输入诊断未做（与 R28 相同：解析失败 exit 2）。
- 非 Linux 的 `/dev/stdout`+latin-1 输出限制未变。