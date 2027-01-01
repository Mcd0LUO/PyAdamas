# Known Issues and Limitations

> Historical entries below cite pre-migration C runtime paths such as
> `runtime/rt_any.c`; the runtime kernels now live under `runtime/selfhost/` with
> public declarations in `runtime/rt_api_*.h` and remaining C units in `runtime/`.

This page summarizes compiler issues found while dogfooding PyAdamas against the
pya numpy-style workload (pya-dogfood), together with the limitations and
workarounds that remain. There are currently no numbered blocking issues. For
general CPython compatibility differences see [compatibility.md](compatibility.md),
and for language rules see [language.md](language.md).

## Scope and Reproduction

- Reproduction files: `D:/code/py/pya-dogfood/compiler-issues/` (`lib*.py`,
  `repro_pkg/`); fixed items 01-10 are archived under `resolved/`.
- Environment: `D:/code/py/PyAdamas/build/win/pyadamas.exe` (win64 target,
  MinGW-w64).
- Comparison script: `D:/code/py/pya-dogfood/test_numpy.py`.
- Module cache: after changing class layouts (e.g. adding `__matmul__` or other
  methods/dunders), there is no need to manually clear
  `%TEMP%/pyadamas-sh-modcache`; cache entries record transitive dependency
  source hashes and rebuild automatically when dependencies change (old entries
  without dependency records rebuild once).

## Fixed Issues

| ID | Area | Original problem | Status / regression |
|---|---|---|---|
| 01 | Module member table | `from m import CONST` and `m.CONST` failed because the module member table was not modeled | Fixed; `resolved/01_module_const_member.py`, `lib01.py` |
| 02 | `isinstance` through a module alias | `isinstance(x, np.ndarray)` reported `isinstance target shape` | Fixed; `resolved/02_isinstance_module_attr.py`, `lib02.py` |
| 03 | Return type convergence | Branches returning int/float/bool converged to float and lost the scalar type | Fixed; `resolved/03_return_type_convergence.py` |
| 04 | Branch assignment ABI | Assigning an unknown branch to a float slot triggered `E3101 machine: direct argument class mismatch` | Fixed; `resolved/04_branch_assign_abi_mismatch.py` |
| 05 | Loop variable inference | A reused integer loop variable with `+=` was inferred as float, reporting `subscript index type float` / `augassign` | Fixed; `resolved/05_int_loop_var_float_index.py` |
| 06 | Parameter type inference | An unannotated parameter type was inferred from the first call site, so polymorphic helpers failed to compile | Fixed; `resolved/06_param_type_inference_from_callsite.py` |
| 07 | Conditional expression types | `ifexp` branches `list[int]` / `list[unknown]` were not unified | Fixed; `resolved/07_ifexp_branch_types.py` |
| 08 | Starred forwarding | Module function `*args` forwarding reported `expr bin Starred` | Fixed; `resolved/08_starred_forward.py` |
| 09 | Class instance slicing | Class instance slicing `a[1:3]` and `isinstance(k, slice)` were unsupported | Fixed; `resolved/09_class_slice.py` |
| 10 | Builtin name collision | An exported function named like a builtin (`np.round`) crashed when called through a package alias; `round` was restored | Fixed; `resolved/10_builtin_name_collision.py` |
| 11 | Slice assignment syntax | Class instance slice assignment `a[1:3] = 9.0` was not lowered; the `__setitem__` check was moved earlier in `src/lower/stmt.py` and `gen_slice_value` is called from `gen_cls_setitem` | Fixed; `11_slice_assign_syntax.py`, `tests/run/class_slice_setitem.py` |
| 12 | Chained subscript | A subscript after a mixed-return `__getitem__` reported `object is not subscriptable`; added `pa_dyn_call_getitem` in `runtime/rt_dyn.c` and `PYADAMAS_RC_INSTANCE` dispatch in `pa_any_index` (`runtime/rt_class.c`) | Fixed; `12_chained_index_after_slice.py`, `tests/run/class_chained_getitem_float.py` |
| 13 | Re-exported class construction | Constructing a package re-exported class linked against the wrong symbol; `pymodcls_construct` in `src/lower/pymodcls.py` now uses the defining module's `layouts[ci].mod/name` | Fixed; `13_reexport_class_ctor.py` |
| 14 | Cross-module operator scalar RHS | A scalar right operand of a cross-module class operator was passed as 0; `emit_pm_dunder2` in `src/lower/op.py` converts when `pt` is empty/unknown and `(pt or "unknown") != aty` | Fixed; `14_operator_scalar_rhs_main.py` |
| 15 | Missing return annotations | Unannotated / cross-module scalar returns were corrupted; `src/lower/pymodimp.py` falls back to same-module top-level function return types and `src/lower/pymod_dispatch.py` infers unannotated method return types after scanning top-level functions | Fixed; `15_unannotated_return.py` |
| 16 | Slice omitted fields | Omitted slice fields were the `INT64_MIN` sentinel instead of `None`; slice fields now use `Optional[int]` with the `pa_dyn_none()` singleton, `.start` / `.stop` / `.step` are statically `int \| None`, `slice()` follows CPython `slice(stop)` / `None` semantics, and bounds map back via `pa_slice_bound_opt`; `pa_is_slice` also handles exact-RC mode without indexing | Fixed; `16_slice_sentinel.py`, `tests/run/class_slice_getitem.py` |
| 18 | Generic scalar to float | `float(generic_scalar)` failed; added `pa_dyn_call_float` in `runtime/rt_dyn.c` and `__float__` support in `pa_any_to_f64` / `pa_any_to_f64_t` (`runtime/rt_any.c`) | Fixed; `18_float_generic_scalar.py`, `tests/run/class_chained_getitem_float.py` |
| 19 | Dynamic receiver `isinstance` | Calling a `*args` method after `isinstance(v, m.Box)` on a dynamic receiver failed; `narrow_isinstance` in `src/lower/assertions.py` now narrows attribute-expression class targets | Fixed; `19_dynamic_varargs_method.py` |
| 20 | `int \| None` zero confusion | `int \| None` treated `0` as `None`; `None` is now represented by the immortal `pa_dyn_none()` singleton box while integers stay bare `i64` (`runtime/rt_any.c`, `rt_str.c`, `rt_core.c`, `rt_format.c`, and `src/lower/{base_a,ir,op_eq,match,print_call,call_c,itertools,cimport,expr2,stmt}.py`); `Optional[bool]` / `Optional[float]` now use boxed values and the same None singleton; lowering changes are gated by `EmissionPolicy.dynamic_values`, and `--mode=canonical` keeps the old serialization shape | Fixed; `20_optional_union_zero.py`, `tests/run/optional_int_none_zero.py` |
| 22 | Cross-module float tuple return | Returning a `(float, float)` tuple across modules was corrupted; added `tuple_box_targets` in `src/lower/promote.py` and prevented unboxed float bit leaks in `src/lower/base_a.py` and `src/lower/infer.py` | Fixed; `22_xmodule_float_tuple.py` |
| 23 | NaN in list | Putting `np.nan` (negative quiet NaN `0xFFF8000000000000`) into a list segfaulted; tag discrimination is guarded by `pa_nanbox_on \|\| pa_nanbox_int_tag` (`runtime/rt_internal.h`, `runtime/rt_any.c`); also fixed `_d_bits` in `stdlib/struct.py` returning low byte `1` instead of `0` for NaN (matches IEEE-754 and CPython `000000000000f8ff` / `000000000000f87f`) | Fixed; `23_nan_in_list_arg.py`, `tests/run/neg_quiet_nan_list.py` |

During fix verification, two related fixes were made: `gc_scan_registers()` in
`runtime/rt_core.c` did not zero the `jmp_buf` (Win64 `pa_win_setjmp` writes only
the first 80 bytes; the trailing 176 bytes of uninitialized stack words were
conservatively scanned by GC, triggering `refcount decrement on a freed object`
in `closure_cycle_gc_skips_finalizer.py`), and `tests/runtime/dyn_meta_test.c`
gained an `int pa_nanbox_on;` stub to fix Linux linking.

### Additional Fixed Issues

| Area | Original problem | Status / regression |
|---|---|---|
| Function-value parameters | Calling a parameter that holds a function (`apply_one(func, x)`) reported `call argument count mismatch: func`; inferred module function signatures refresh each round and keep open-arity parameters, and local slots/parameters shadowing a same-named module function are called as local function values | Fixed; `tests/run/function_value_param.py` |
| Mixed return types | A function returning both a class instance and a `tuple` / `list` corrupted values; when the return type erases to `unknown`, float/bool/None elements of fixed tuples (including nested tuples) are re-boxed in the unknown domain | Fixed; `tests/run/mixed_return_tuple_unknown.py` |
| Builtin name shadowing | User functions/globals/locals shadowing `abs` / `round` / `len` / `str` / `max` / `sum` / `issubclass` etc. did not win at name calls; name calls now prefer user bindings, and the `np.abs` package attribute path works | Fixed; `tests/run/builtin_name_shadowing.py` |
| Subdirectory local imports | `import numpy` from a subdirectory (e.g. inside `compiler-issues/`) reported `unsupported: import numpy`; `pymod_local_source` / `pymod_root_candidates` in `src/lower/pymod.py` now take `abspath` of the source path and search upward from the script's absolute directory instead of the process cwd | Fixed |
| Module cache staleness | Changing a class definition left stale vtable slots; `src/driver/mod.py` writes a transitive dependency source hash (`deps` file) per module cache entry, validates all transitive dependencies before a cache hit, and rebuilds affected modules when a dependency's class layout/source changes | Fixed; automatic invalidation (see scope note on module cache) |
| `math.*` generic scalars | `math.*` did not accept generic scalars; `mod_coerce_raw` in `src/lower/native.py` routes `unknown` / `object` / `Any` / union values through `pa_any_to_f64` (supports `__float__`) for `float` parameters, and known classes declaring `__float__ -> float` are called directly through the vtable | Fixed |

## Remaining Limitations and Workarounds

No numbered blocking issues remain. The following limitations are still present.

### Dynamic `**kwargs` Functions Cannot Be Exported from Packages

- **Symptom**: a function using `*args, **kwargs` (for example `sort`) exported
  from a package fails to compile because the module member table is not
  modeled.
- **Scope**: plain `*args` and `*args` plus keyword-only parameters work (for
  example `meshgrid`, `broadcast_arrays`, and the old form of `gradient`).
- **Workaround**: use explicit fixed parameters, plain `*args`, or `*args` plus
  keyword-only parameters for functions exported from packages; avoid dynamic
  `**kwargs` on exported package functions.

### `np.gradient` 2D Container Type

- **Symptom**: for 2D input, `np.gradient` returns an `ndarray` (stack) rather
  than a `list`. `g[0]` / `g[1]` semantics match NumPy, but
  `isinstance(g, list)` is false.
- **Workaround**: treat the result as an `ndarray` and index it directly; do not
  rely on `isinstance(g, list)`.

### `shutil.rmtree` Symbolic-Link TOCTOU Race

- **Symptom**: `shutil.rmtree` checks each path with `lstat` and then lists /
  removes entries by path. A static symlink is detected and refused, but on a
  tree that another process can modify, a directory can be replaced by a
  symlink between the check and the following `listdir` / removal, so the
  recursion can act through the link on files outside the intended tree.
- **Scope**: PyAdamas ships the plain recursive variant, not CPython's
  fd-based race-free version (recorded in the `stdlib/shutil.py` module
  docstring); `onerror` / `onexc` are not supported and `ignore_errors=True`
  also hides these failures. See the `shutil.rmtree` row in
  [compatibility.md](compatibility.md).
- **Workaround**: do not run `rmtree` on a directory whose parent or contents
  are writable by untrusted or shared users; create the tree to be removed
  under a private directory writable only by the current user, or delete
  entries individually after verifying that you own them.

### Windows Socket, `poll` and vthread Boundaries

- **`FIONBIO` toggling**: blocking socket calls inside vthreads temporarily
  switch the per-socket non-blocking flag (`runtime/rt_net_win.c`). Do not use
  the same socket for concurrent blocking calls from several OS threads
  (`PYADAMAS_VT_M>1`); use one owner thread per socket, or set the socket
  explicitly non-blocking (`setblocking(False)`) and drive it with readiness
  waits.
- **`socketpair()` over loopback TCP**: emulated with a temporary `127.0.0.1`
  listener plus a loopback connection. The accepted peer is validated against
  the connecting socket's local address / port and mismatches are closed and
  retried, so there is no mis-delivery; however, a local process racing the
  ephemeral port can cause accept retries. Do not treat `socketpair()` as a
  private channel against hostile local users.
- **`poll` on non-socket handles**: the Windows compatibility layer reports
  pipes, files and other CRT handles as ready for the requested read / write
  events without checking for data or EOF. Readiness is advisory; reads must
  tolerate empty results / `EAGAIN` instead of assuming data is present.
- **Finite timeouts inside a vthread**: the network wait helpers
  (`wait_readable` / `wait_writable` and the socket layer) slice a finite
  timeout into `poll(0)` + `pa_vt_sleep(1)` steps, so a vthread yields instead
  of blocking the M scheduler thread. Only the generic `pa_vt_wait_fd` entry
  still calls `poll` directly for a finite timeout, and no current caller
  passes one (see the platform notes in [net.md](../design/net.md)).
- The full list of differences is in the `socket` / `net` (Win64) row of
  [compatibility.md](compatibility.md).

## Related Documents

- [compatibility.md](compatibility.md): complete list of CPython compatibility
  differences and open semantic items.
- [language.md](language.md): language reference.
- [container-boundary.md](container-boundary.md): container boundary contract.
