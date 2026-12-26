# Dynamic Method Call Lowering

Dynamic calls on `unknown` receivers (`unknown_receiver.method(...)`) compile to
a runtime name lookup with an inline cache. The data layer (class name table,
module registration, and runtime MRO resolution) provides the metadata.

## Call-site shape

```python
first = xs[0]          # first: unknown
first.get()            # dynamic call through the name table
```

Lowered IR:

```text
clos = CallRt DynResolveSite(site_id, self, name_str)   # returns 2-word closure pointer {code, n_caps}
r    = Call(a=clos, args=[self, *args], dyn_boxed_args=?)
```

- `DynResolveSite` looks up or fills the site's monomorphic cache (`{cid, fn}`)
  at runtime by `site_id` and returns a pointer to the closure slot in that
  cache. `Call` reuses the existing uniform calling convention (integer
  arguments in integer registers, return in `%rax`, float arguments boxed in
  the unknown domain and unboxed by the shim/wrapper).
- Each call site has one `site_id` (a lowerer counter); caches live in a fixed
  runtime array, so no `.bss` is emitted per call site.

## Method side: dynamic entry wrappers

A real method body's ABI follows its **static signature** (floats in XMM,
integers in GPRs, float return in XMM0). A dynamic call site does not know the
signature, so codegen emits a **dynamic entry wrapper** for every dynamically
callable method (a separate symbol with a normal function frame and CFI):

- Entry: uniform convention (self and arguments as 8-byte words; floats boxed
  in the unknown domain).
- Body: unbox words according to the real signature: float parameters use
  `pa_dyn_unbox_f64`, others move directly.
- Call the real method body through the static vcall (the wrapper is per-class,
  so the self type is known).
- Return: float results are boxed with `pa_any_from_f64`, others pass through
  (`None` -> 0).
- The name table stores the wrapper address, not the method body address.

## Dynamically callable condition

Name-table entries carry
`{name, slot, wrapper, min_args, max_args, flags}`:

- `flags` bits: `has_float_params`, `has_float_ret`, `has_varargs`,
  `has_kwonly`, `has_defaults`.
- After a `DynResolveSite` hit, the runtime checks that `argc` is within
  `[min_args, max_args]` and that no float-related unsafe bit is set; otherwise
  it raises `TypeError` instead of producing a wrong value.
- Supported arity: self plus up to 5 parameters (once integer registers are
  exhausted, dynamic calls are rejected with a message suggesting annotations or
  `isinstance`).

## Inline cache

`pa_dyn_slot_cached(cache, vt, name)` implements the cache. `DynResolveSite`
uses its instance version:

1. Read `obj`'s vtable -> `meta[8]` stable class id.
2. Compare with the site's cached class id; on a hit return the wrapper directly.
3. On a miss, resolve the name along the MRO, validate callability, and fill the
   cache (a different class overwrites the cache = monomorphic; polymorphic
   sites fall back to resolution on every call until multi-way caching is added).

## Tests

- Positive: `first = xs[0]; first.get()` (xs of type `Any`/`list[Any]`) works
  for an int-returning method and matches the static version byte-for-byte.
- Negative: float parameter/return methods and mismatched default-argument calls
  raise `TypeError` at runtime (message includes the method name and a hint).
- Cache: the same call site receiving two different receiver classes in turn
  returns correct results in both cases (cache overwrite path).
- `PYADAMAS_DEBUG_DYN=1` exposes lookup/cache hits.

## Current scope and next steps

- Dynamic entry wrappers cover float signatures; Win64 has its own wrapper
  emission (`abi_emit_dynw_win64` in `src/backend/win64.py`).
- Dynamic property reads use the same table and cache; property setters and
  dynamic attribute writes are separate paths.
- Dynamic keyword arguments, property descriptors, and more than 5 parameters
  are not supported and fail with `TypeError`.
