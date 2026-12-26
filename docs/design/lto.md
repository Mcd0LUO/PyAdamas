# Cross-Module LTO

`PYADAMAS_LTO=1` enables an explicit opt-in cross-module link-time optimization
on Linux `x86_64-sysv` with `-O2`/`-O3`. For an entry that directly imports one
module, calls to pure integer leaf functions of that module are replaced with
constant returns, direct argument moves, or binary integer operations, removing
the cross-module indirect call. The optimization uses module summaries
extracted from the optimized IR of the same compilation; with `PYADAMAS_LTO`
unset, O0/O2/O3 behavior and output are unchanged.

## Scope and switches

- Applies only to `build`/`run`, `-O2`/`-O3`, `x86_64-sysv`, non-`--asan`,
  non-`-c` compilation. `-O0`, `asm`/`check`, Win64, AArch64, `--asan`, and
  compile-only paths ignore `PYADAMAS_LTO=1`.
- Explicit switch: `PYADAMAS_LTO=1`; any other value or unset disables it. The
  default path does not read summaries, recompile the entry, or use LTO
  temporary directories.
- Not combined with PGO: when both `PYADAMAS_LTO=1` and `PYADAMAS_PGO_*` are set,
  PGO is ignored per [pgo.md](pgo.md); LTO uses only the closed-world subset
  described here.
- Does not modify runtime/ABI, versions, package management, or the default
  optimization pipeline; does not pass `-flto`/`--gc-sections`, splice sources,
  or regex-rewrite assembly.

## Strict closed-world subset

Calls in the entry `__pa_main` are rewritten only when all of the following
hold; otherwise the original indirect call and module initialization path are
kept.

1. **Entry import shape**: the entry source has exactly one top-level
   `from <module> import name[, name...]`; no aliases (`as`), `*`, second import
   (including inside functions), `import <module>`, or dynamic/reflective calls.
   Reflection detection uses the structured AST and rejects names/attributes
   such as `globals`/`locals`/`vars`/`dir`/`getattr`/`setattr`/`delattr`/
   `hasattr`/`eval`/`exec`/`compile`/`__import__`/`importlib`/`builtins`/
   `__builtins__`/`__dict__`/`__getattribute__`/`__setattr__`/`__delattr__`/
   `__class__`/`__mro__`/`__subclasses__`/`__globals__`/`__code__`/
   `__closure__`/`__loader__`/`__spec__`. The entry may contain other ordinary
   statements and helper functions, but only calls in `__pa_main` are optimized.
2. **Dependency module shape**: the imported module source allows only plain
   top-level `def`; no imports, classes, assignments, expression statements,
   default parameters, `*args`/`**kwargs`, decorators, or synthesized methods.
   Every top-level function must take only `int` parameters, return `int`, and
   be a single-basic-block pure leaf function containing only parameter
   `load.slot`, `const.int`, `mov`, `bin.add/sub/mul/and/or/xor`, and `return`
   (both operands of a binary operation must come directly from parameters;
   functions with constant operands are not summarized and the module falls back
   conservatively).
3. **Module initialization and non-rebinding**: module `__pa_init` must be a
   single block containing only `const.str` initialization of `__name__`/
   `__file__`, unique assignments of `func.addr` to function globals, paired
   `pa_rc_inc`/`pa_rc_dec`, and a return. Each exported function global is
   written exactly once in the module (that init assignment); module functions
   must not write globals or call anything. Summaries are extracted from the
   optimized IR of the same compilation; LTO module compilation bypasses the
   normal modcache and recompiles `.s`/`.o` under the current entry's temporary
   directory, avoiding stale summary caches.
4. **Entry call-site binding and dominance proof**: the entry IR has exactly one
   `import.module`; for each candidate function, the local function global has a
   single `store.global` whose value comes from the corresponding
   `load.global <module>.<name>`, the extern module global is never written in
   the entry, and the local function global has no second write in any entry
   function. The `__pa_main` CFG must prove the exact order `import.module` ->
   extern `load.global` -> local `store.global` -> callee `load.global` -> `call`
   using reachability and dominance (each step must dominate the next; within a
   block instruction indices must strictly increase), not linear block numbers.
   The entry IR rejects EH (`eh.*`/`setjmp`), generators, `observable_frames`,
   handler/closure marks, `rw_slot`/`guarded_index` implicit writebacks, and
   `.extern` reads/writes/calls or writes to dotted extern module globals. The
   call site must be an indirect `call` in `__pa_main` returning `int`, with the
   callee vreg uniquely defined by the local function global's `load.global`;
   the argument count must match the summary's exact signature, the global
   function type must match the summary signature verbatim, and each argument
   must have a unique `int` type definition that dominates the call. The module
   summary also verifies the callee's formal parameter slots: valid, `int`
   typed, non-duplicated, and binary summary parameter indices in range.
5. **Same-source snapshot and preserved semantics**: the LTO entry reads a
   read-only source snapshot before first compilation and recompiles from the
   same snapshot; module summaries come from the same module compilation. Only
   the `call` instruction is replaced with `const.int`, `mov`, or `bin.*`;
   `import.module`, module initialization, module object linking, function
   global bindings, and RC operations are preserved, so module initialization
   dependencies and order are unchanged. Argument evaluation instructions remain
   before the call site, preserving argument side effects and order; argument
   instructions remain even for constant returns. With `PYADAMAS_VERIFY_IR`,
   `verify_pass_ir` runs again on the rewritten entry IR when a summary is used.

## Implementation

- `src/driver/lto.py`: source closed-world validation, module IR summary
  extraction, entry binding proof, and IR call replacement.
- `src/driver/compiler.py`: calls `lto_compile_hook` after optimization and
  before backend emission; module mode extracts summaries, entry mode applies
  them after module closure.
- `src/driver/cli.py`: sets `build.lto_active` only for eligible `build`/`run`
  invocations; recompiles the entry with summaries after module closure; cleans
  up only files registered by the current LTO build.
- `src/driver/mod.py`: in LTO mode modules bypass the normal modcache and are
  recompiled from current sources in a per-build `lto-<pid>-<seq>` directory
  with explicit `mod-<hash>.s/.ir/.o` files; cleanup removes only registered
  files and empty directories.
- `src/driver/base.py`: `BuildContext` gains `lto_active` (default off),
  `lto_base`/`lto_dir`, and entry source snapshot fields.
- `bootstrap/interfaces.py`: declares IR utilities used by `pc.ir`
  (`ir_func_succs`, `ir_func_preds`, `ir_dominators`, `ir_dominates`,
  `ir_set_number`, `ir_reset_inst`, `ir_inst_rebuild`, `verify_pass_ir`).

## Usage

```bash
COMPILER=build/native/pyadamas
SRC=your_lto_case.py

# Baseline: LTO off
PYADAMAS_LTO=0 "$COMPILER" build -O2 -o /tmp/lto_base "$SRC"
# Candidate: LTO on
PYADAMAS_LTO=1 "$COMPILER" build -O2 -o /tmp/lto_cand "$SRC"
python3 "$SRC"
/tmp/lto_base
/tmp/lto_cand
```

A suitable case imports pure integer helpers (`add`/`xor`/`const_step`) from a
module and calls them in a hot loop; compare the entry assembly for eliminated
`call *` instructions, output, and binary size.

## Tests and gates

- `bootstrap/test_lto.py`: 7 cases covering summary extraction and the three
  replacements (constant return, direct argument pass, binary operation),
  preserved argument side effects/`import.module`, and negative cases (module/
  entry rebinding, extern writes, aliases/double imports, default parameters,
  non-pure functions, extra init calls, EH/implicit writeback, non-int
  arguments, non-dominating bindings, formal slot type mismatch).
- `bootstrap/test_lto_native.py`: 3 cases with a candidate compiler binary:
  real `build -O2/-O3`, CPython output comparison, entry `call *` elimination,
  module init and symbol preservation, O0 fallback; negative cases (module
  rebinding, float signatures, double imports) keep indirect calls and identical
  output; modcache interaction and cleanup verified.
- Gate lanes: `test_lto`, `test_lto_native`.
- Quick checks: `python3 -m unittest bootstrap.test_lto` and
  `python3 bootstrap/test_lto_native.py build/native/pyadamas`.

## Limits

- Only optimizes calls from entry `__pa_main` to a single directly imported
  module; not module-to-module, entry helpers, multiple imported modules,
  cyclic imports, or indirect function values.
- No function-identity guard fallback, no dead module/function/global removal,
  no change to module initialization; unsupported: `list`/classes/containers/
  floats/unknown/exceptions/generators/reflection/dynamic writes/default
  parameters/decorators/varargs.
- Does not handle `bin.div/mod/pow/shl/shr` or binary summaries with constant
  operands; no nested expressions, multi-block functions, or calls.
- Not combined with PGO; does not change O0/Win64/AArch64/`--asan`/`asm`/
  `check`/compile-only paths.
