# Container Boundary: Source x Target x Operation

This page describes the current contract and implementation of the container
boundary. The core rules are: **dynamic values must pass runtime checks before
entering a static container view; static concrete containers and mutable
dynamic containers must not share storage; failures must occur before any write
and leave the original object unchanged.**

Implementation: `src/lower/base.py` (alias conflicts and dynamic check codes),
`src/lower/coerce.py` (`check_list_actual` / `coerce_declared`),
`src/lower/container_inference.py` (bare container annotation recognition),
`src/lower/op.py` / `op_eq.py` (literals and parameter-entry guards),
`src/lower/sequence_ops.py` (extend/slice bulk writes, nested descriptor strings,
stable class IDs, dict key/value domain flags), `runtime/selfhost/` and
`runtime/rt_api_values.h` (`pa_dyn_check` / `pa_dyn_check_dict` /
`pa_dyn_check_nested`), and the dictionary shape snapshots and compiler marks
in the selfhost dictionary kernels.

## 1. Terms and representations

| Tag | Meaning | Example |
|---|---|---|
| S | Static concrete container | `list[int]`, `list[str]`, `dict[str, int]` |
| H | Bare container / type hole | `x: list = []`, `x: dict = {}`, unannotated variables |
| D | Open dynamic container | `list[object]`, `list[unknown]`, `dict[str, object]`, `dict[unknown, unknown]` |
| L | Literal / newly created container | `[1, 2]`, `{"x": 1}`, `{**src}` |
| U | Variable/parameter without declared annotation (inferred type) | `xs` in `def f(xs): ...` |

Bare `list`/`dict` annotations are type holes, not equivalent to explicit
`list[object]`/`dict[str, object]`: holes can be filled with a concrete type,
so initialization of holes keeps the existing permissive behavior
(`name_bare_container_ann`, `strict_lit`); explicit dynamic annotations go
through strict alias checks.

## 2. Source x target x operation matrix

| Source -> target | Operation / entry | Decision and action | Object after failure | Implementation |
|---|---|---|---|---|
| S -> explicit D (same level or nested list/dict) | Direct argument, method, callback, return value, dict literal value, explicit variable declaration | **Compile-time rejection** (diagnostic: `int list cannot share storage with a mutable dynamic list`); literals L, bare holes H, and unannotated U are exempt; `list[float]` dynamic views and open elements are exempt | No executable is produced | `list_alias_conflict` / `dict_alias_conflict` / `check_list_actual` / `check_dynamic_list_param` / `gen_dict_literal` / return paths |
| D `list[unknown]` -> S `list[int]` | Direct call, method, callback/indirect call, imported function, explicit parameter entry, `extend`, slice assignment | **Runtime per-element check** (kind 5); valid values share the same list and writes are allowed; mismatch raises `TypeError` | Check happens before the write; original list unchanged | `check_int_list_words`, `emit_dyn_list_param_guards`, `prepare_list_bulk_write`, `pa_dyn_check` |
| D `list[unknown]` -> S `list[str]` / `list[bytes]` | Explicit parameter entry (including methods/callbacks/imported functions), `extend`, slice assignment | **Runtime per-element check** (kind 6, type codes 4/5); valid values share; mismatch raises `TypeError` | Check before write; original list unchanged | `emit_dyn_list_param_guards`, `prepare_list_bulk_write`, `pa_dyn_check` |
| D `dict[...]` -> S `dict[str, int]` / `dict[str, str]` | Direct call, method, callback, imported function, explicit dict parameter entry, `{**src}` unpack | **Runtime per-key/value check** (`pa_dyn_check_dict`, using dict metadata `key_kind` / `key_own` / `val_own` / `packed_keys` to distinguish static literals, heap values, and dynamic values); valid values share or copy; mismatch raises `TypeError` | Check before write/update; original dict unchanged | `check_int_list_words` dict branch, `emit_dyn_list_param_guards`, `gen_dict_unpack`, `pa_dyn_check_dict` |
| D -> S `dict[..., float/bool/big]` | Same as above | Non-empty dynamic dicts **fail closed** with `TypeError` (cannot just change the static type); empty dicts are accepted; compiler-created static float/bool/big key/value tables carry `DICT_F_*` marks and pass | Rejected before write | `dyn_elem_check_code` kind 7, `pa_dyn_check_dict`, `dict_mark_bits` / `mark_dict_typed` |
| D `list[unknown]` -> S nested `list[list[...]]` / `list[dict[...]]` | Direct call, method, callback, imported function, explicit parameter entry, assignment, `extend`, slice assignment | **Runtime recursive check** (`pa_dyn_check_nested`, descriptor `l...`/`d...`): verifies inner container types, scalar representations, class instances, and empty containers layer by layer; valid values share; any layer mismatch raises `TypeError` | Check before write; original object and inner containers unchanged | `dyn_desc_of`, `dyn_emit_nested_check`, `check_int_list_words`, `emit_dyn_list_param_guards`, `prepare_list_bulk_write`, `dyn_assign_check`, `pa_dyn_check_nested` |
| D `dict[...]` -> S nested `dict[..., list[...]]` / `dict[..., dict[...]]` | Parameter entry, assignment/return, `{**src}` unpack | **Runtime recursive check**: outer key/value metadata fast path plus inner recursive checks; valid values share or copy; mismatch raises `TypeError` | Check before update/copy; original dict unchanged | `dyn_desc_of`, `gen_dict_unpack`, `pa_dyn_check_nested` |
| D `list[unknown]` / `dict[..., unknown]` -> S `list[Cls]` / `list[list[Cls]]` / `dict[str, list[Cls]]` | Parameter entry, assignment, bulk writes, unpack | **Runtime class-instance check** (stable class id = FNV-1a 64 of qualified class name, same as runtime class metadata); local classes and imported user module classes are supported; mismatch raises `TypeError` | Check before write; original object unchanged | `cls_boundary_hash`, `dyn_desc_of` (`c<id>;`), `pa_is_instance_of`, `pa_dyn_check_nested` |
| D -> S numeric Optional elements | List/dict parameters, nested rows, set keys, bulk writes and dict unpacking | `I` accepts a bare integer or None; `O` and `F` accept the corresponding bool or float box or None. Incompatible words raise `TypeError`. Matching raw bool/float lists are boxed into a temporary for bulk copies, not reinterpreted in place. | Check or convert before modifying the destination | `dyn_desc_of`, `dyn_check_nullable`, `prepare_list_bulk_write` |
| D -> D | Any transfer/write | **Shared storage**; no rebuild or conversion | No failure path | Existing dynamic representation |
| L / H / U -> any | Literal construction, bare hole initialization, inferred parameters | Literals constructed for the target; bare holes allow filling empty containers; unannotated inferred parameters keep the existing permissive entry guards | No failure path | `gen_list_typed_literal`, `gen_dict_unpack`, `emit_dyn_list_param_guards` |
| Static float list <-> dynamic view | Argument/bulk write | Keeps the `elem_kind=4` dynamic write guard; not rejected as a static concrete alias | Guard before write | `list_alias_conflict` exemption, `pa_dyn_list_arg_check` |

## 3. Check, boxing, borrow, and transfer conventions

- **Checks**: static alias conflicts are rejected at compile time; dynamic to
  static scalar elements (int/str/bytes) and dict keys/values are checked at
  runtime. `list[int]` uses kind 5, `list[str]/bytes` uses kind 6, dicts use
  `pa_dyn_check_dict`; float/bool/big targets check compiler marks (static type
  tables pass, dynamic tables fail closed). Nested containers and class elements
  use a prefix descriptor string (`i/s/b/f/o/g/I/O/F/?/c<id>;/l<e>/d<k><v>`) to call
  `pa_dyn_check_nested` recursively; dict keys/values first take the
  `key_kind` / `key_own` / `val_own` / `packed_keys` metadata fast path, then
  check item by item as needed.
- **Dict key/value domain flags**:
  `DICT_F_KEYFLOAT/KEYBOOL/KEYBIG/VALFLOAT/VALBOOL/VALBIG` are set by the
  compiler in table creation, promotion, and copy paths (`dict_mark_bits` /
  `mark_dict_typed`), and preserved by `dict_refresh_flags` on shape refresh and
  packing; unmarked dynamic dicts stay fail-closed.
- **Boxing/conversion**: dynamic `int`/`str`/`bytes` share the existing
  representation after the type code is confirmed; changing the static type does
  not assume representation equality. `{**src}` validates before copying via
  `pa_dict_update`; `extend`/slice/index writes validate before modifying.
- **Borrow/sharing**: static concrete containers and explicit dynamic containers
  do not share storage (compile-time rejection); dynamic containers passing the
  check share the same object when entering a static parameter view, and writes
  are visible to the original object. Bare holes, literals, and unannotated
  inferred parameters keep existing open/inference semantics.
- **Transfer/failure state**: all runtime guards run before writes, `append`,
  `extend`, slice assignment, and dict updates; failure raises `TypeError` and
  leaves the caller's original list/dict unchanged. Tests:
  [container equivalence](../../tests/run/container_boundary_equiv.py),
  [nullable elements](../../tests/run/optional_dynamic_numeric_container_guard.py)
  and [cross-module mutation](../../tests/modules/nullable_scalars/main.py).

## 4. Coverage and verification

- `tests/run/container_boundary_equiv.py`: valid values, mismatched values, and
  unchanged-original checks for the same dynamic list/dict passed through direct
  arguments, methods, and callbacks; covers `list[int]`, `list[str]`,
  `dict[str, int]`, `dict[str, str]`, `dict[str, float]`, `extend`, slice
  assignment, dict unpacking, plus nested forms `list[list[int]]`,
  `list[list[str]]`, `list[dict[str, int]]`, `dict[str, list[int]]`,
  `dict[str, list[str]]`, `dict[str, dict[str, int]]`, empty inner/outer
  containers, local classes `list[Item]` / `list[list[Item]]`, nested
  unpacking/assignment/`extend`, and static float/bool/big dict parameter entries.
- Cross-module behavior is covered by `tests/run/container_boundary_equiv.py`
  and the P0 container-boundary cases under `tests/p0/` (`test_dynamic_container_boundaries`,
  `test_explicit_container_cross_rejects`, `test_container_operations_rejects`,
  `test_nested_list_aliases`, `test_imported_mapping_promotions`, and related
  topics); run them with
  `python tools/table_suite.py --compiler build/win/pyadamas.exe --suite p0 --topic p0_test_dynamic_container_boundaries --jobs 8`.

## 5. Known boundaries and next steps

- Nested descriptors cover `int/str/bytes/float/bool/big`, nullable `int`,
  `bool` and `float`, local and imported user classes, lists and dictionaries.
  Numeric Optional sets use a key check on the underlying dictionary. Other
  optional targets, arbitrary unions, tuples, functions and native standard
  library classes do not have general recursive descriptors. A successful
  check validates the current contents, not future writes via another alias.
- Cross-module stable class IDs rely on `cls_id_hash` matching word 8 of runtime
  class metadata; native standard library classes (`PY_MODULE_PATHS`) are not yet
  covered by descriptor class checks.
- Dict parameter-entry guards and nested checks iterate entries when needed;
  scalar keys/values already use the `key_kind` / `val_own` / `packed_keys` fast
  path. Future work may cache validation results or skip checks at call sites
  proven statically identical.
- A dynamic nested inner `list[float]` accepts only `elem_kind=4` (static float
  list) or an empty list; dynamic mixed inner lists stay fail-closed. Runtime
  float/bool/big key/value dicts created outside compiler table paths lack
  `DICT_F_*` marks and stay fail-closed at entry guards.
- Further work: cover native standard-library classes and generic alias
  conversions requiring whole-container rebuilding. Dynamic nested lists
  in dictionary unpacking must be validated before copying the outer mapping.
