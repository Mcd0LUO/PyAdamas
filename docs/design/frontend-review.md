# Frontend review: constant precision, evaluation order, and syntax boundaries

> Status: all findings in this review are fixed in the worktree and covered by
> regression tests. Section 7 describes the shared numeric scanner and field
> traversal rules. Tests check expression values and execution positions,
> not only whether an AST is produced.

## 1. Status and evidence

| Priority | Finding | Status | Evidence |
|---|---|---|---|
| P1 | `big` compound constants dropped the parent operation beyond the signed 128-bit boundary | Fixed | [desugar.py](../../src/frontend/desugar.py) `FoldVal` with `st=1` (i128 value) / `st=2` (exact decimal) and `exact()`; [class_desugar.py](../../src/frontend/class_desugar.py) `fold_big_ann`; [big_int_const_fold_exact.py](../../tests/run/big_int_const_fold_exact.py) |
| P1 | Lambda default side effects were hoisted before conditional expressions and short-circuit operators | Fixed | [class_desugar.py](../../src/frontend/class_desugar.py) `lambda_mode` 1/2; [expr_gen.py](../../src/lower/expr_gen.py) and [closure.py](../../src/lower/closure.py) `emit_lambda_value`; [lambda_eval_order.py](../../tests/run/lambda_eval_order.py) |
| P1 | Complex literals and dataclass compound float defaults were read from display text | Fixed | [parser_methods2.py](../../src/frontend/parser_methods2.py) `.17e` `ftext` for float/complex; [desugar.py](../../src/frontend/desugar.py) `fold_as_float`; [desugar_dataclass.py](../../src/frontend/desugar_dataclass.py); [float_complex_exact_payload.py](../../tests/run/float_complex_exact_payload.py), [float_complex_payload_xmod](../../tests/modules/float_complex_payload_xmod) |
| P2 | Unrelated function parameters shadowed builtins; `try.else` and assert messages were missed or evaluated eagerly | Fixed | [desugar.py](../../src/frontend/desugar.py) `collect_stmt_binds`/`collect_scope_binds`; [class_desugar.py](../../src/frontend/class_desugar.py) lexical builtin flags and `elsebody`; [assertions.py](../../src/lower/assertions.py) `gen_assert` message in the fail block; [desugar_scope_nested_shadow.py](../../tests/run/desugar_scope_nested_shadow.py), [try_else_assert_lazy.py](../../tests/run/try_else_assert_lazy.py) |
| P2 | Invalid statement boundaries, parameters, numbers, exception structure, format strings and walrus uses compiled | Fixed | 19 negative cases in [tests/fail](../../tests/fail) (`syntax_*.py`), parser/lexer validation in [atom.py](../../src/frontend/atom.py), [parser_methods2.py](../../src/frontend/parser_methods2.py), [parser.py](../../src/frontend/parser.py), [lexer.py](../../src/frontend/lexer.py) |
| P2 | f-string subexpression positions were lost; the standalone checker disagreed on positional-only parameters with `**kw` | Fixed | [parser_methods2.py](../../src/frontend/parser_methods2.py) `_Parser_fstring_pos`/`_Parser_fstring_sub_index`/`_Parser_fstring_map_lines`; [methods.py](../../src/typecheck/methods.py) `_Checker_check_call_sig`; `test_fstring_expression_lines`, `test_fstring_diagnostic_range`, [posonly_kw_duplicate_name.py](../../tests/run/posonly_kw_duplicate_name.py) |

Verification (Linux x86_64, CPython 3.14.4):

- `python3.14 bootstrap/test_build.py ReentrantLowerTests.test_fstring_expression_lines` - passes.
- `python3.14 bootstrap/test_codegen.py build/native/pyadamas CodegenTests.test_fstring_diagnostic_range` - passes.
- All new `tests/run` cases above are in the required list of
  [selfhost_standalone.py](../../tools/selfhost_standalone.py).
- `bash tools/checkall.sh --merge` - `failed=[]`.

## 2. Which frontend is audited

```text
production compile: read_source -> pc_parse_source -> parser.Lexer -> Parser
                   -> desugar_module(dc=0) -> Lower
diagnostics:       pc_parse_located -> same Lexer / Parser, captures error cursor
auxiliary:         standalone lexer -> token display; frontend -> desugar_module(dc=1)
standalone check:  typecheck.run_main -> Parser -> Checker.check_module (bare AST)
```

[selfhost_manifest.py](../../tools/selfhost_manifest.py) groups the standalone
lexer separately from the production parser. See
[compiler.py](../../src/driver/compiler.py),
[parser_main.py](../../src/frontend/parser_main.py) and
[desugar_dataclass.py](../../src/frontend/desugar_dataclass.py) before assuming
which path is production. [CLI check](../../src/driver/cli.py) goes through the
compile chain, not the [standalone Checker](../../src/typecheck/main.py).
Display and production modes differ for dataclasses, and `dump_node` text does
not show `ftext`, `elsebody`, defaults or exception types.

## 3. Silent semantic deviations fixed

### 3.1 Big-integer folding keeps the whole tree exact

```python
x: big = (2 ** 128) % 7
print(x)
```

The exact value is `4`; previously the right-hand side became
`Constant(big 340282366920938463463374607431768211456)` (the `2 ** 128`
subtree) and `-(1 << 128)` became positive. [desugar.py](../../src/frontend/desugar.py)
`FoldVal` now returns the exact result of each node: `st=0` not foldable,
`st=1` fits signed 128-bit (`val`), `st=2` larger exact decimal (`dec`), with
`exact()` converting `dec` to an arbitrary-precision integer. Parent operations
consume `exact()` instead of treating an overflowing child as the root result.
[class_desugar.py](../../src/frontend/class_desugar.py) `fold_big_ann` replaces
the value only when the root result is exact; negative `st=1` results keep the
canonical negative-literal form. `desugar_dataclass.py` uses the same `FoldVal`
path for dataclass defaults.

Regression: [big_int_const_fold_exact.py](../../tests/run/big_int_const_fold_exact.py)
covers `2 ** 128 % 7`, `//`, unary negation, addition, shifts, bitwise
operations, negative bases and zero multiplication, plus the existing
[big_int_const_fold.py](../../tests/run/big_int_const_fold.py).

### 3.2 Lambda creation and default evaluation happen at the expression site

```python
def mark() -> int:
    print(88)
    return 3

print(1 if True else (lambda x=mark(): x)())
print(False and (lambda x=mark(): x)())
```

CPython prints `1` and `False` without calling `mark`. Previously the
synthetic function definition was hoisted to `pre` before the statement and its
default evaluation happened there. Now
[class_desugar.py](../../src/frontend/class_desugar.py) marks the hoisted
declaration with `lambda_mode = 1` (code and signature only) and leaves a
`Name` marker with `lambda_mode = 2` at the original expression site.
[mod.py](../../src/lower/mod.py) `gen_funcdef` compiles the code for
`lambda_mode == 1` without creating a closure;
[expr_gen.py](../../src/lower/expr_gen.py) dispatches `lambda_mode == 2` to
[closure.py](../../src/lower/closure.py) `emit_lambda_value`, which evaluates
defaults and captures current cells at that point.

Regression: [lambda_eval_order.py](../../tests/run/lambda_eval_order.py) checks
untaken `IfExp` and `BoolOp` branches (zero evaluations), taken branch (exactly
once), argument order (earlier argument side effects first), loop iteration
(fresh closure and default per iteration) and raising defaults caught by the
correct handler.

### 3.3 Float and complex values use an exact payload

| Input | Previous observation | Current behavior |
|---|---|---|
| `print((1234567j).imag)` | `const.float 1234570` | `.17e` `ftext` payload in [parser_methods2.py](../../src/frontend/parser_methods2.py); lowering reads `float(n.ftext)` in [expr_gen.py](../../src/lower/expr_gen.py) |
| dataclass field `value: float = 1.0000001 + 2.0` | `Constant(3)` -> `const.int 3 -> convert float` | [desugar_dataclass.py](../../src/frontend/desugar_dataclass.py) folds via `fold_as_float` and stores `.17e` `ftext`; `1.0000001` and `2.0` stay float operands |

Canonical `.6g` display in `head` is unchanged; the exact payload travels in
`ftext`, which is copied by node cloning, default encoding and parallel
packets ([base.py](../../src/driver/base.py) already includes it). Regression:
[float_complex_exact_payload.py](../../tests/run/float_complex_exact_payload.py)
covers direct prints, dataclass defaults, function and lambda defaults and
match patterns; [float_complex_payload_xmod](../../tests/modules/float_complex_payload_xmod)
covers cross-module payload transfer.

## 4. Valid-source false rejections fixed

### 4.1 Per-scope binding for builtin names

```python
a = [1, 2, 3]
print(a[slice(1)])

def unused(slice: int) -> int:
    return slice
```

Adding the unrelated function previously made both O0 and O2 fail with
`unsupported: subscript index type slice`; the same happened to `map`, `filter`
and `range` when an unrelated function used that name as a parameter.
[desugar.py](../../src/frontend/desugar.py) now builds binding sets per lexical
scope (`collect_stmt_binds` / `collect_scope_binds`);
[class_desugar.py](../../src/frontend/class_desugar.py) keeps separate `allow_*`
and `lex_*` flags with `enter_lex_binds`/`enter_class_binds` and
`save_flags`/`restore_flags`, so function parameters and locals shadow builtins
only inside that function while module-level builtins remain usable.
Regression: [desugar_scope_nested_shadow.py](../../tests/run/desugar_scope_nested_shadow.py).

### 4.2 `try.else` and assert message desugaring

[class_desugar.py](../../src/frontend/class_desugar.py) desugars `Try.elsebody`
as its own statement block, and the lowerer
([assertions.py](../../src/lower/assertions.py) `gen_assert`) emits the assert
message expression only in the failure block after the condition branch, so
`assert True, (lambda: ...)()` never evaluates the message. With lambda
evaluation deferred to the expression site (section 3.2), generator
expressions and lambdas in `else` and assert messages lower like ordinary
statements. Regression:
[try_else_assert_lazy.py](../../tests/run/try_else_assert_lazy.py) covers
lambdas and generator expressions in `try.else`, untaken assert messages,
taken assert messages and integer message conversion.

## 5. Invalid-input acceptance fixed

The audit listed 19 hand-picked negative cases rejected by CPython
`compile(source, "input.py", "exec")` but accepted by the project. Each now
has a `tests/fail/syntax_*.py` file run by the compile suite
([compile_suite.py](../../tools/compile_suite.py)):

| Group | Files | Check point |
|---|---|---|
| Statement boundaries (3) | `syntax_stmt_boundary_adjacent.py`, `syntax_stmt_boundary_indented.py`, `syntax_stmt_double_semicolon.py` | [atom.py](../../src/frontend/atom.py) `parse` / `parse_suite` simple-statement list grammar, legal trailing semicolon preserved |
| Calls (2) | `syntax_call_pos_after_kw.py`, `syntax_call_dup_keyword.py` | [parser_methods2.py](../../src/frontend/parser_methods2.py) `parse_primary` records argument order and explicit keys |
| Parameters (4) | `syntax_param_duplicate.py`, `syntax_param_default_before_required.py`, `syntax_param_double_slash.py`, `syntax_param_bare_star.py` | `parse_arguments` / `parse_lambda_params` shared parameter state machine (`/`, bare `*`, defaults, duplicates) |
| Exceptions (2) | `syntax_try_without_handler.py`, `syntax_try_else_without_except.py` | `parse_try` requires `except` or `finally`; `else` requires `except` |
| Numbers (5) | `syntax_num_double_underscore.py`, `syntax_num_hex_double_underscore.py`, `syntax_num_trailing_underscore.py`, `syntax_num_leading_zero.py`, `syntax_num_exp_trailing_underscore.py` | [number.py](../../src/shared/number.py) validates the original spelling in both lexical paths |
| Number and statement (1) | `syntax_num_bad_binary_digit.py` | Invalid binary digit rejected in the literal; trailing token cannot become a second statement |
| Format string (1) | `syntax_fstring_bad_conversion.py` | `parse_fstring_values` requires `:` or `}` immediately after the conversion character |
| Walrus (1) | `syntax_walrus_bare_statement.py` | Parenthesis constraint checked in the grammar context that allows named expressions |

Both lexical entry points now reject the invalid numeric literals
(`1__2`, `0x__A`, `10_`, `1e1_`, `0b102`, `012`), so display and production
paths agree on these cases.

## 6. Diagnostics and type-check boundary fixed

- **f-string positions.** For `a = 1`, `b = 2`, then
  `print(f"id={a+1}")` on line 3, the inner `BinOp(+)` and `Name(a)` now carry
  line 3 and `FormattedValue(conv=-1)` carries line 3.
  [parser_methods2.py](../../src/frontend/parser_methods2.py)
  `_Parser_fstring_pos` maps the raw token offset through `body_line`/`body_col`,
  `_Parser_fstring_sub_index` converts a sub-parser line/column back to an
  offset, and `_Parser_fstring_map_lines` shifts the parsed subtree lines.
  For `print(f"{a+}")`, `check --diagnostics=json` now reports `E1002` at
  line 3, column 12, endLine 3, endColumn 13 (the `}`), instead of the outer
  closing parenthesis. Regression:
  `bootstrap/test_build.py::ReentrantLowerTests.test_fstring_expression_lines`
  and `bootstrap/test_codegen.py::CodegenTests.test_fstring_diagnostic_range`.
- **Standalone Checker.** For
  `def f(a: int, /, **kw: int) -> int: return a + kw["a"]` called as
  `f(3, a=5)`, CPython prints `8` and the production path lowers it.
  [methods.py](../../src/typecheck/methods.py) `_Checker_check_call_sig` now
  lets a keyword matching a positional-only parameter be captured by `**kw`
  and checks its type against `kwarg_ty`, while still rejecting duplicate
  bindings for parameters without `**kw`. Regression:
  [posonly_kw_duplicate_name.py](../../tests/run/posonly_kw_duplicate_name.py)
  and [call_keyword_conflicts.py](../../tests/run/call_keyword_conflicts.py).

## 7. Shared frontend rules (implemented)

1. **Numeric scanning.** [number.py](../../src/shared/number.py) consumes the
   radix prefix, digit runs, fraction, exponent and imaginary suffix through
   each lexer’s cursor. It checks separators against the original spelling
   and rejects nonzero leading-zero integers. The display lexer retains byte
   columns, ASCII suffix checks and signed-word display; the parser retains
   character columns, identifier checks and `INT`/`INTU64`/`INTBIG` payloads.
   [test_build.py](../../bootstrap/test_build.py) `test_numeric_lexer_contracts`
   checks token text, display values and error cursors.
2. **Field roles.** [desugar.py](../../src/frontend/desugar.py) `NODE_ROLES`
   and `role_nodes` select children for binding, lambda detection and rewriting.
   Split child ranges separate walrus targets from values, match subjects from
   guards and unconditional operands from short-circuit tails. Function defaults
   belong to the outer scope; function and class bodies enter separate scopes.
   [class_desugar.py](../../src/frontend/class_desugar.py) retains ordered `if`
   groups and separate `try` suites. Branch and message expressions stay in
   place; only synthetic declarations go into `pre`. `test_desugar_field_roles`
   checks both `dc` modes, including class keywords and handler type expressions
   at the AST level, not support for arbitrary metaclasses or dynamic exceptions.
   [match_guard_desugar.py](../../tests/run/match_guard_desugar.py) checks that
   only a matching pattern evaluates the guard’s lambda default.
3. **Keep the acceptance layering.** Invalid inputs assert rejection stage,
   position, exit code and no leftover target file; valid inputs compare O0/O2,
   CPython-comparable semantics and real parallel parsing tests in
   [test_codegen.py](../../bootstrap/test_codegen.py). Canonical seed output
   and bootstrap stay unchanged; any canonical fixture change is reviewed, not
   bulk-refreshed.

## Verification commands

```bash
python3.14 bootstrap/test_build.py ReentrantLowerTests.test_numeric_lexer_contracts ReentrantLowerTests.test_desugar_field_roles
python3.14 bootstrap/test_build.py ReentrantLowerTests.test_fstring_expression_lines
python3.14 bootstrap/test_codegen.py build/native/pyadamas CodegenTests.test_fstring_diagnostic_range
bash tools/checkall.sh --case big_int_const_fold_exact.py
bash tools/checkall.sh --case lambda_eval_order.py
bash tools/checkall.sh --merge
```
