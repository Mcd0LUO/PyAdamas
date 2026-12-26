# Type Narrowing (`T | None`)

## Goals and invariants

- Narrowing **only affects static types**, not runtime representation:
  `T | None` remains `TyKind::Optional` and slots still hold an 8-byte word
  (int/pointer); narrowing replaces `Symbol::ty` with the inner type within a
  statement region.
- It shares semantics with `typing.Optional[T]` (both resolve to
  `TyKind::Optional`).
- Narrowing is **conservative**: only statically provable patterns narrow; when
  a pattern cannot be proven, the original type is kept (no false rejections).

## Supported patterns

| # | Pattern | Tests |
|---|---|---|
| 1 | Inside both branches of `if x is not None:` / `if x is None: ... else:` | `tests/run/narrow_optional.py` (one/three) |
| 2 | Early return: after `if x is None: return ...` the rest is non-None | same (two) |
| 3 | Truthiness: `if xs:` (containers/optional containers) removes None in the branch | same (four) |
| 4 | `assert x is not None` | same (five) |
| 5 | Short circuit: right operand/branch body of `if b is not None and b.v > 0:` | same (six); `narrow_all` collects all conjuncts |
| 6 | Multi-member unions: `int \| str \| None` removes only None, leaving `int \| str` | `tests/narrow_optional_static.py` |
| 7 | Reassignment after narrowing: `x = other` updates the type and does not freeze the narrowed result | `tests/run/narrow_optional.py` (eight/nine) |
| 8 | Loop body: `while cur is not None:` makes `cur` non-None inside the body | `tests/run/class_vtable_polymorphism.py` |
| 9 | Attributes: after `if self.x is not None:`, `self.x.foo()` is allowed | `tests/class_vtable_polymorphism.py` |

## Tightening: using `T | None` without a None check is an error

```python
def f(x: int | None) -> int:
    return x + 1
# error: 'x' may be None here; check it first (if x is not None:) or use assert
```

Covered "uses": binary arithmetic/comparison (ordering comparisons; `is`/`==`
None checks themselves do not count), unary operations, attribute access, and
subscripting. Function arguments are **not** covered (`assignable` remains
permissive toward `Optional[T]` to avoid mass false rejections).

## Implementation notes

- `narrow_on(cond, truthy)` recognizes `is [not] None`, `not`, bare-name
  truthiness, and single-level attributes, returning a `Narrowing` (old
  `Symbol*` type plus attribute key); `narrow_all` expands `and`/`or`
  conjunctions/disjunctions (`A and B` true implies both true; `A or B` false
  implies both false).
- `stmt_if`: each branch runs `restore_types()`, evaluates the condition, runs
  `narrow_all`, checks the body, then **calls `merge_in()` before restoring
  narrowing** (the reverse order would overwrite definite branch-end types with
  Optional); an implicit empty `else` also narrows under "condition is false".
- `stmts()`: when a single branch always leaves, subsequent statements are
  narrowed under "condition is false" (early-return pattern).
- `stmt_while`: the loop body narrows under "condition is true"; no reverse
  narrowing after exit (zero iterations are possible).
- `declare()`: assigning a definite value to a variable annotated `T | None`
  updates the slot type to the definite type (otherwise branch merging in
  `if x is None: x = 0` would merge Optional back). This applies only to
  Optional; other annotations (float, etc.) keep existing slot semantics.

## Known boundaries

- **Cross-module**: union/Optional signatures are not serialized in member
  tables (`enc_type` encodes Unknown with member tables using the unknown code),
  so cross-module calls degrade to unknown. `check` is wider than `build`, in
  line with "prefer missed reports".
- Subscripting/method calls on `unknown` remain dynamically allowed.
- `isinstance` narrowing and walrus (`(x := d.get(k)) is None`) were not
  supported historically; see the flow-narrowing section below for the current
  support.
- `T | None` for C struct/union pointers (cimport return values) does **not**
  report "may be None": that is pointer nullability, not Python None semantics
  (otherwise `cstruct_offset_fields`, `c_float32_marshaling`, and `cimport_union_packed_array` would be
  falsely rejected).

## Flow-sensitive narrowing

### Assignment-aware None narrowing (`PYADAMAS_NARROW_FLOW`, default on)

Older narrowing only recognized the `is not None` direction. Two rules are now
enabled by default (`PYADAMAS_NARROW_FLOW=0` reverts to the old behavior; sampled
assembly is byte-identical when disabled):

1. **`is None` direction**: for Optional or unions containing None, narrow the
   slot to the `None` type; assignments inside the branch then take the
   `declare()` "None placeholder -> definite type" path. Annotated Optional
   variables behave the same (`v: list[int] | None` with
   `if v is None: v = []`). Defensive `if x is None:` on non-nullable concrete
   types does not narrow (so the branch body does not become a wall of errors).
2. **`or` drops None**: `a or b` evaluates `b` only when `a` is falsy, and None
   is falsy, so None from non-final operands cannot be the result; the result
   type joins without None, making `v = d.get(k) or []` a `list[int]`. `and` is
   unchanged (None on the left may be the result).

```python
v = d.get(k)          # v: list[int] | None
if v is None:
    v = [0]           # slot type becomes list[int]
len(v)                # ok
```

Regression: `tests/run/narrow_none_reassign.py` (list/str/int/tuple/class,
`is not None`/`assert`/early return/else/walrus/annotated Optional/chained
`or`/reassignment, byte-identical to CPython 3.14 under -O0..-O3 and ASan).

### Falsy-guard assignment and Optional truthiness (`PYADAMAS_NARROW_FALSY` / `PYADAMAS_UNKNOWN_DIV`, default on)

1. **Assignment fixes the type under `if not v:`**: inside the branch, `v` of
   type `T | None` may be None or an empty container, so narrowing to either is
   unsafe. The branch keeps `T | None` conservatively for non-assigning uses
   (`v.append(1)` still reports may-be-None), but once assigned inside the
   branch the slot takes the assigned type, and the exit merge yields `T`:

   ```python
   v = d.get(k)          # list[int] | None
   if not v: v = [0]     # assignment in branch -> slot = list[int]
   len(v)                # ok
   ```

   The same applies to `if v: ... else: v = ...`, `elif` chains, walrus, and
   nested branches. It does not cross loops (zero iterations leave None
   possible) or new scopes.

2. **Optional truthiness (None vs empty container)**: the final slot type may
   be `T`, but `v` at the condition may still be None. Optional truthiness uses
   the runtime `pa_truth_unknown` (checks str/list/dict lengths by RC kind; the
   `None` singleton box and integer `0` are falsy, the bool singleton follows
   its payload), matching CPython. Float/complex inner types keep the old path.

3. **`object has no method 'read_text'` (`PYADAMAS_UNKNOWN_DIV`)**: single-file
   `check` does not resolve imports, so `pathlib.Path` is unknown under `check`,
   and `binop_type` previously returned float for any `/` involving unknown,
   turning `ROOT / "x"` into float and producing downstream "float object has no
   method ..." errors. Now `/` stays unknown (dynamic lane) when the other side
   is non-numeric (str/bytes/container/Path/class instance), and stays float when
   the other side is numeric. `Path / str` keeps the existing `TyKind::Path`
   branch.

Regression: `tests/run/narrow_falsy_reassign.py` (byte-identical to CPython
3.14.4; -O0/-O2 same result, including empty-container/None/empty-string
truthiness); negative case `tests/unsupported/narrow_falsy_use.py` (falsy branch
used directly as a container without assignment remains rejected); static tests
`tests/narrow_optional_static.py`, `tests/unknown_div_static.py`.

## Remaining false positives and gaps

| Case | Symptom | Cause | Possible direction |
|---|---|---|---|
| `base64.py:482` | `acc * 85 + _b85dec[c]` reports may-be-None | `[None] * 256` then filling ints gives element type `int \| None`; code intentionally relies on `except TypeError` | Treat Optional arithmetic inside `try/except TypeError` as valid, or track filled ranges for container placeholders (a new flow-analysis layer) |
| `xml/dom/pulldom.py:110` | `self.lastEvent[1]` reports container may be None | Field assigned `[None, None]` then `lastEvent[1]` (None element) assigned back -> field becomes `list \| None` | Same container-placeholder issue (field variant) |
| `modulefinder.py:442` | `parent.__name__` reports may be None | `determine_parent()` unannotated with a `return None` branch infers `Module \| None`; call site relies on an external invariant | Needs cross-function invariants; genuinely Optional |
| `multiprocessing/util.py:182` | `sun_path_len < _SUN_PATH_MAX` | `_SUN_PATH_MAX` assigned via if/elif/else (108 / 104 / `None if os.name=='nt' else 92`) merges to `int \| None` at module level | Conditional definitions/platform constants |
| `if not v: v.append(...)` (no assignment) | `len(v)`/method call still reports may be None (pinned by `tests/unsupported/narrow_falsy_use.py`) | Optional falsy may be None or empty container; narrowing to T allows None method calls (wrong value), narrowing to None rejects empty containers | Only assignment-based narrowing is safe without more analysis |
| `if self.v is None: self.v = ...` | Attribute targets only narrow in the `is not None` direction; `is None` branch assignments do not change field type | Attribute assignment goes through class field paths | Needs attribute-side narrowing-assignment coupling |
| Narrowing + assignment leaking out of a loop body | After `if v is None: v = []` in a `for/while` body, zero iterations leave `v` None but the exit static type is list (only `for` target variables join back) | Correct fix is loop-exit merge (entry type join body-end type); the baseline had the same issue for annotated Optional | Implement loop-exit merge |
