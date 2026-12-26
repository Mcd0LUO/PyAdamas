# Dynamic Value Representation

The dynamic `object` / `unknown` domain uses **8-byte canonical singleton
boxes**, which removes the historical ambiguity of `None`, `False`, and `0`
sharing one untagged machine word. Static domains (`int`, `bool`, `None`) still
use static machine-word representations. The 16-byte `PaDynamic` proposal,
container slot widening (slots remain 8 bytes), and a cross-module dynamic ABI
migration have **not** been implemented and are not part of the current plan.

## Current implementation

Encoding of dynamic values in an 8-byte machine word:

| Dynamic value | Machine-word encoding | Ownership / lifetime |
| --- | --- | --- |
| `None` | Process-wide immutable `PYADAMAS_RC_JSONNULL` singleton box | Interned, never freed; `None is None` is always true |
| `True` / `False` | Process-wide immutable `PYADAMAS_RC_JSONBOOL` singleton boxes (payload 1 / 0) | Interned, never freed; boolean identity holds |
| `int` (including `0`, `1`) | Raw machine word | Direct value, no box |
| `float` | `PYADAMAS_RC_CPYFLOAT` box | RC heap value (existing implementation) |
| `str` / `bytes` / containers / instances | RC heap object pointer | Existing ownership rules |

- **Conversion entry points**: the static <-> dynamic boundary is lowered by
  `coerce` / `coerce_receiver`. Passing `None` into `unknown` emits
  `pa_dyn_none()`; `bool` emits `pa_dyn_bool(v)`; `Optional[non-numeric T]` and
  `unknown` encode/decode through `pa_dyn_from_optional` /
  `pa_dyn_to_optional`. `int | None` also uses `pa_dyn_none()` for `None` and a
  raw `i64` for integers in normal builds (`--mode=canonical` keeps the legacy
  shape); `slice` object `start`/`stop`/`step` fields use the same Optional
  representation. `Optional[bool]`/`Optional[float]` still use the static
  `False`/`0.0` empty-value convention (see "Remaining boundaries" below).
- **JSON**: `json.parse` `null` / `true` / `false` share the same canonical
  singletons as language `None` / `True` / `False`; `json.stringify`, `str`,
  `repr`, `print`, `isinstance`, identity, and equality agree.
- **Dynamic operations**: `pa_any_is_none` recognizes only the `None` singleton
  (and the NaN-box path's None tag), never a raw `0`. Dynamic equality follows
  Python value semantics: `0 == False` and `0 == 0.0` are true, `0 is False` is
  false.
- **Container keys**: `dict[object]` / `set[object]` keep Python equality and
  hashing behavior (`None` is distinct; `False` and `0`, `True` and `1` share
  equal keys and keep the first inserted key object); printing keys and `is` no
  longer conflate them.
- **Control flow and defaults**: function/method defaults, missing defaults for
  cross-module module functions and module class methods, missing `dict.get`
  values, `Optional[unknown]` printing/`str`/`repr`, closure-captured literal
  `0`, generator/async-generator `send(None)`, and similar boundaries use the
  canonical singleton boxes and do not leak a raw `0`.
- **Slot type state machine**: `unknown` local slots are not upgraded to raw
  scalar types at write sites, so branches writing `None`/`bool` and scalars to
  the same slot cannot mix two encodings (for example the `dp = None` branch in
  `argparse`).

## Verified dynamic-domain matrix

Regression tests: `tests/run/dynamic_none_bool_identity.py` (also in
`tests/gate/quick.list`), plus updated expectations in
`tests/run/dynamic_integer_boxes.py` and `tests/run/517_json_dynamic.py`.

Coverage:

1. Dynamic `object` display: `print` / `str` / `repr` for `None`, `True`,
   `False`, `0`, `1`, `0.0`, floats, strings, and empty strings; `bool()`
   truthiness and `isinstance(..., bool/int/...)`.
2. Identity and equality: `is` / `is not` / `==` / `!=`, including static `None`
   comparisons with dynamic values and chained comparisons.
3. Containers: `list[object]`, `tuple[object, ...]`, `dict[object, int]` (key
   merging/order/length), `set[object]` (`len`/`in`); `dict.get` distinguishes a
   present `0` from a missing `None`.
4. JSON: `null`/`true`/`false` after `parse` for `is`/`==`/`bool`/`isinstance`/
   `stringify`/`str`/`repr`.
5. Boundaries: `Optional[unknown]` `str`/`print`, typed `to_int`/`to_bool`,
   writing dynamic `0` into `list[int]`, closure-captured/default literal `0`,
   and generator/async-generator `yield`/`send` with `None`/`False`/`0`.

## Numeric queries and suspension points

- `dict[K, int/float/bool].get(k)` checks hit/miss before boxing and returns
  `None` only on a miss. A mismatched default is evaluated once; on a hit the
  original value type is preserved, while a same-typed default stays on the
  static path.
- `next` with a mismatched default and the two-argument `anext` form share the
  dynamic scalar rules. Heterogeneous `yield` does not apply arithmetic
  promotion; `False`, integers, and floats remain distinguishable at the
  consumer.
- Indirect closure-call results are registered only once. Direct `await` chains
  cancel from the leaf frame and keep bindings alive between dequeue and
  re-enqueue; if a child coroutine catches cancellation and returns, the parent
  receives that result.
- The [differential matrix](../../tests/diff/semantic_cases.py) covers key
  deletion, reinsertion, growth, and unpacking; two closures sharing one object
  destroy it only once when leaving scope.
- Repeatedly closing a delegating generator runs inner and outer cleanup only
  once; after an async iteration exits early and is explicitly closed again,
  subsequent reads return defaults. Three-layer cancellation tests verify
  exception propagation and normal return after inner cancellation handling.

## Remaining boundaries

- **Static nullable numeric slots**: `int | None` uses the immortal
  `pa_dyn_none()` singleton box to distinguish `None` from `0` (locals/globals,
  default arguments, return values, class fields, `list`/`dict`, dynamic
  boundaries, `str()`/`print`/indexing/tuple elements all use the new
  representation; `--mode=canonical` keeps the legacy `0` empty shape).
  `Optional[bool]`/`Optional[float]` still use `False`/`0.0` as the empty value
  (slot width/ABI unchanged). Writing a tagged `None` from dynamic
  `object/unknown` into an `Optional[bool]`/`Optional[float]` slot raises a
  definite `TypeError` (no longer treating the dynamic box as an integer or
  address); writing a dynamic non-string into `Optional[str]` is rejected too.
  Assigning `list[object]/list[unknown]` directly to an
  `Optional[bool]`/`Optional[float]` element container intercepts tagged `None`
  at the assignment boundary; `list[int | None]` can accept dynamic
  `None`/integers directly because they share the singleton box.
  `in list[int | None]`, `repr(int | None)`, and the legacy numeric Optional
  restrictions for `Optional[bool]`/`Optional[float]` remain explicit `E2001`
  rejections; un-decoded nested containers and per-element rebuilding still need
  representation/ABI review.
- **Global rebinding**: unannotated module dicts rebound between different
  concrete numeric types produce an error, preventing reuse of the first layout
  with silent truncation. Use explicit `dict[K, object]` when mixed storage is
  needed.
- **Container slots and cross-module ABI**: container elements remain 8-byte
  slots; cross-module module-function/module-class interfaces still pass
  simplified static type tables without per-element runtime tags; mixed dynamic
  containers rely on the canonical singleton convention rather than per-value
  tags.
- **16-byte `PaDynamic`**: a former long-term proposal (unified tag+payload,
  widened container slots, full ABI migration); not implemented due to migration
  surface and cost. The current implementation uses the 8-byte canonical
  singleton boxes.
- **Existing capability gaps**: dynamic builtins such as `hash(None)` are not
  wired yet; local module imports (relative/absolute local `.py`) remain
  compile-rejected; direct `print` of `set[object]` keeps the `<set object>`
  convention and semantics are verified via `len`/`in`/container tests; explicit
  static annotations to `bool`/`float` still coerce per language rules (not the
  same as CPython ignoring annotations).

## Why not extend the R144 integer box with special cases

The R144 `PYADAMAS_RC_ANYINT` only boxed overflowing integers; `None`, `False`,
and `0` still shared the same raw `0`. Adding more special boxes for individual
scalars would fork equality/hashing/dict keys/JSON/type introspection everywhere
and still fail to unify `is`/`isinstance`/`repr`. The current design makes the
two scalars requiring unique identity (`None`, `bool`) immutable canonical
singletons and keeps integers as raw words, aligning dynamic-domain semantics
with CPython while avoiding the high-risk migration to 16-byte container slots
and a full cross-module ABI change.
