# Backend review: branch semantics, constant facts, and the machine-call boundary

> Status: all correctness findings in this review are fixed in the worktree and
> covered by regression tests. Section 6 distinguishes implemented boundaries
> from future pre-print validation. See [machine contract](../../bootstrap/test_machine_contract.py)
> and [machine schedule](../../bootstrap/test_machine_schedule.py).

## 1. Status and evidence

| Priority | Finding | Status | Evidence |
|---|---|---|---|
| P1 | x86 O2/O3 dropped the unordered jump and treated NaN as false depending on block order | Fixed | [emit.py](../../src/backend/emit.py) `gen_branch`, [o2a.py](../../src/backend/o2a.py) `o2_emit_fp_truth_branch`, [expr_gen.py](../../src/lower/expr_gen.py) float `not` whitelist; [float_truth_branch.py](../../tests/run/float_truth_branch.py), `test_float_truth_branch_layouts` |
| P1 | Multi-defined vregs were used as unique constants: integer O2 and short strings even at O0 | Fixed | [analysis.py](../../src/backend/analysis.py) publishes `cstr_*`/`cdef_*` only for `def_count == 1`; [o2.py](../../src/backend/o2.py) and [emit_alu.py](../../src/backend/emit_alu.py) require `def_count == 1`; `test_multidef_constants_not_folded` |
| P1 | ARM64 scalar programs were blocked by compiler-injected module metadata | Fixed | [facts.py](../../src/shared/facts.py) `EmissionPolicy.scalar_profile`; [mod2.py](../../src/lower/mod2.py) rejects observed metadata and omits unobserved metadata globals; [cli.py](../../src/driver/cli.py) enables the profile for non-canonical AArch64; [test_codegen.py](../../bootstrap/test_codegen.py) `test_arm64_emission_without_toolchain` |
| P2 | ARM64 truth conditions used raw machine words for floats and strings | Fixed (emission level) | [aarch64.py](../../src/backend/aarch64.py): `fcmp d0, #0.0` with `b.ne`, `ldr x9, [x9]` length load, `cset eq/ne` for `un.not`; asserted in `test_arm64_emission_without_toolchain` |
| P2 | Short-string comparison fusion called the runtime while a float value was live | Fixed | [emit_alu.py](../../src/backend/emit_alu.py) `gen_cmp_branch_str` jumps directly to the unequal edge when lengths differ; canonical keeps the seed `pa_str_eq` path; [str_const_branch_fpslot.py](../../tests/run/str_const_branch_fpslot.py) |
| P2 | Registered runtime calls lacked symmetric result-class verification | Fixed | [machine.py](../../src/backend/machine.py) `machine_verify_runtime_result`; `test_runtime_result_class` |
| P2 | Liveness, register-allocation and FP-slot iteration had fixed round caps | Fixed | [analysis.py](../../src/backend/analysis.py), [o2_ra2.py](../../src/backend/o2_ra2.py), [o2_fpslot.py](../../src/backend/o2_fpslot.py) use predecessor worklists without round budgets |

Verification (Linux x86_64, CPython 3.14.4):

- `python3.14 bootstrap/test_machine_contract.py` - 13 tests pass.
- `bash tools/checkall.sh --case float_truth_branch.py` - O0/O2/O3 match CPython.
- `bash tools/checkall.sh --merge` - `failed=[]`.
- ARM64 ELF and QEMU execution are still validated separately by
  [check_arm64_target.py](../../tools/check_arm64_target.py), which requires a
  cross toolchain and `qemu-aarch64` and is not part of the merge gate.

## 2. x86: float truth no longer depends on block order

```python
def probe(x: float) -> int:
    if x:
        return 7
    return 9

print(probe(float('nan')))
```

CPython prints `7`. A float is true iff it is not equal to zero and is ordered.
`ucomisd` sets `ZF=1` and `PF=1` for NaN; a branch that only tests `jne` and
`jp` for the true edge is correct only when the false edge is fallthrough.
The fix expresses `unordered || not_equal_zero` in one place and lets the
layout layer drop only provably redundant unconditional jumps:

- `src/backend/emit.py` `gen_branch` emits the full float-truth branch.
- `src/backend/o2a.py` `o2_emit_fp_truth_branch` handles the machine-instruction
  path for O2/O3.
- `src/lower/expr_gen.py` allows `IR_FLOAT` in the `not` whitelist so `not x`
  uses the same truth conversion.

Regression: [float_truth_branch.py](../../tests/run/float_truth_branch.py)
checks `if x`, `bool(x)`, `not x` and `x != 0.0` for `+0.0`, `-0.0`, positive
and negative values and NaN; it is in the required list of
[selfhost_standalone.py](../../tools/selfhost_standalone.py).
`test_float_truth_branch_layouts` forces true-next, false-next and neither
adjacent for SysV and Win64 at `opt2` 0 and 1, asserting `jne`+`jp`, no
redundant `jmp` when the false edge is next, and the `jp`/`je`/skip sequence
when the true edge is next. Text-only or memory-only comparison is not enough
because both paths can share the same wrong branch.

## 3. x86: constant facts are published only for single definitions

The IR verifier requires a definition on every path to a use; it does not
require SSA. `analyze_liveness` counts definitions and previously cleared
`cdef_val` on duplicates but other tables still trusted the last definition:

- Integer: `o2_analyze` wrote `gimm_val[v] = 29` in traversal order for a
  diamond that defined `v` as 13 and 29; `src_mop` then returned `movq $29, %rax`
  at the join even at O0. Both ABIs were affected.
- String: `cstr_txt`/`cstr_len` kept `'b'` for a vreg defined as `'a'` and
  `'b'`; `cmp_strconst_operand`/`gen_cmp_str` emitted `cmpb $98, 0(%r10)`
  even at O0, which is wrong for the left path.

Fix:

- `src/backend/analysis.py` collects definitions first and publishes
  `cstr_txt`, `cstr_len`, `cdef_val` and `cdef_known` only for vregs with
  `def_count == 1`; `-1` remains a valid integer constant, so unknown is
  represented by `CDEF_UNKNOWN` plus `cdef_known`.
- `src/backend/analysis.py` `src_mop` requires `def_count[v] == 1` before
  substituting `gimm_val`.
- `src/backend/o2.py` `o2_analyze` and the related immediate users require
  `def_count == 1`.
- `src/backend/emit_alu.py` short-string constant paths require
  `def_count == 1`.

Regression: `test_multidef_constants_not_folded` in
[test_machine_contract.py](../../bootstrap/test_machine_contract.py) builds
integer (13/29) and string (`'a'`/`'b'`) diamonds, asserts
`cdef_known == 0`, `cdef_val == CDEF_UNKNOWN`, `gimm_val == BIG` with
`opt2=1`, `cstr_len == -1`, `cstr_txt == ""`, and no `cmpb $97/$98` in the
emitted text.

## 4. ARM64: scalar profile and type-aware truth

### Module metadata and the scalar runtime

On the default path, `print(1)` failed with
`arm64: unsupported value type str | None for load.global` before assembly
was written, because module metadata (`__package__`, absolute paths and
initialization/release) is not representable by the scalar runtime. The
current behavior:

- `src/shared/facts.py` adds `EmissionPolicy.scalar_profile`.
- `src/driver/cli.py` sets it for `aarch64` when canonical serialization is
  off.
- `src/lower/mod2.py` rejects explicit metadata reads with
  `arm64: module metadata ... is unsupported in scalar profile` and omits
  `__name__`/`__file__`/`__package__`/`__spec__` globals and their entry
  initialization when the program provably ignores them; it does not
  globally disable metadata or switch the seed mode.
- `src/backend/aarch64.py` keeps a scalar type check (`arm_scalar`) that
  rejects unsupported runtime calls and types instead of widening it blindly.

### Truth conditions

`branch` in `src/backend/aarch64.py` now dispatches by type:

- float truth compares with zero: `fcmp d0, #0.0` plus `b.ne` (NaN has
  `Z=0` and is true; `-0.0` has `Z=1` and is false);
- string truth loads the scalar literal length (`ldr x9, [x9]`) before
  `cbnz`;
- `un.not`/bool conversion uses `cset eq`/`cset ne`.

Regression: `test_arm64_emission_without_toolchain` in
[test_codegen.py](../../bootstrap/test_codegen.py) runs every case from
[check_arm64_target.py](../../tools/check_arm64_target.py) at `-O0` and `-O2`
with `asm --target=aarch64-linux`, asserting return code 0, `.arch armv8-a`
present and `__package__` absent. It then emits a float/string truth program
and asserts `fcmp d0, #0.0` and `ldr x9, [x9]` are present at both levels.

Remaining: ELF/object checks and QEMU execution are still covered only by
[check_arm64_target.py](../../tools/check_arm64_target.py), which is not run
by the merge gate. The portable subset for ARM64 division by zero,
floordiv overflow and shift saturation is still an open contract decision
(see [compatibility](../reference/compatibility.md)); those behaviors are not
treated as CPython bugs.

## 5. Fusion call protection and machine verification

### Short-string compare fusion

For `if s == 'abc'` with a live float value, the O2 fused path could call
`pa_str_eq` without preserving caller-saved XMM registers. The current fix
in `src/backend/emit_alu.py` `gen_cmp_branch_str` uses proven operand and
literal lengths: when lengths differ it jumps directly to the unequal edge,
so no call happens on the length-mismatch path. The canonical seed path keeps
the old `pa_str_eq` call sequence.

Regression: [str_const_branch_fpslot.py](../../tests/run/str_const_branch_fpslot.py)
exercises `==`, `!=`, empty and longer literals with a live float argument and
is in the required list of [selfhost_standalone.py](../../tools/selfhost_standalone.py).

All 162 x86 call sites now go through `emit_machine_call` in
[FP-slot emission](../../src/backend/o2_fpslot.py). The active row and ABI
select the save mask before the call is printed; each actual call gets its
own save/restore pair. Outlined index reads share the same exemption test.
The accumulator reuse proof tracks the store destination and output position,
allowing one comment, but not a label or debug directive. No pass reads back
assembly lines to recognize calls or stores.

### Runtime result classes

`src/backend/machine.py` now calls `machine_verify_runtime_result` from
`machine_verify_runtime`. It checks the used result register class: `raw`
results are skipped; `tagged`, `writeback` and `unboxed_word` results must not
be float; a used `void` result is rejected; a float result requires a float
signature class and a non-float signature class rejects float values.
`test_runtime_result_class` in
[test_machine_contract.py](../../bootstrap/test_machine_contract.py) checks
negative and positive cases for both targets, including `pa_math_fabs`,
`pa_dict_get`, `pa_any_arith`, `pa_asyncio_run`, `pa_print_lock` and the
`pa_dict_try_get`/`pa_any_to_f64_t` pair.

### Worklist convergence

The fixed 4,000-round liveness limit and the 4,096-round RA/FP-mask limits
were removed in `src/backend/analysis.py` (`analyze_liveness`),
`src/backend/o2_ra2.py` (`ra2_liveness`) and `src/backend/o2_fpslot.py`
(`o2_fpslot_analyze`). They now iterate predecessor worklists with an
in-queue bitmap, so convergence does not depend on an iteration budget. No
real program exceeding the old caps was constructed during the review; the
change removes the risk of reusing a half-converged result silently.

## 6. Architecture assessment and remaining design work

Current snapshot: `src/backend` has 37 files, 24,083 physical lines, 10 files
at 1,000 lines or more. In the manifest groups, `asm` has 36 files, 714
top-level functions and 25 classes; `arm` has 1 file and 10 functions. The
largest functions are `parse_inst` (378 lines), `o2_layout_plan` (293) and
`o2_fpslot_analyze` (266). Counts use physical newlines and CPython AST top-level declarations.

```text
actual x86: projection -> rewrites -> definition and value facts -> selection
            -> schedule -> refresh order if changed -> liveness -> allocation
            -> machine_verify -> layout -> fusion and protected calls -> text
target boundary: verified operands -> unique definition and value facts
            -> machine selection and ABI -> scheduling and allocation
            -> layout / fusion plan (jumps, calls, clobbers, source positions)
            -> final check -> print
```

| Order | Change | Status | Constraint |
|---|---|---|---|
| Guard wrong values | Add join and runtime-result counterexamples to the machine contract tests; add NaN and signed-zero cases to the behavior corpus | Done | Keep O0 projection, O2/O3, text comparison and locked seed accepted independently |
| Isolate target | Add pure-emission ARM cases and type-aware truth checks, then connect [cross-platform acceptance](platform-review.md) | Done for emission and metadata; ELF/QEMU pending | Do not weaken the two full targets for ARM; do not infer runtime capability from ELF |
| Centralize facts | Separate IR rewrite, definition collection and liveness solving in [analysis](../../src/backend/analysis.py); unify symbol, literal and integer proofs | Implemented for literals, immediate operands and runtime double sources | Preserve [scheduling](../../src/backend/machine_schedule.py) alias, exception, generator, line and origin barriers; recompute facts after scheduling |
| Close late transforms | Record events in [function emission](../../src/backend/function_body.py) and fusion branches (consumed instructions, real exits, calls), and remove output scanning | Implemented during emission; not a pre-print verifier | Preserve [MachineFrame](../../src/backend/machine_frame.py), [MachineCall](../../src/backend/machine_abi.py), stack alignment, Win64 shadow space, EH/CFI, GC roots and debug locations |
| Physical boundaries | Limit [parsing](../../src/backend/parse.py) to text compatibility; [layout](../../src/backend/o2_layout.py) plans order and alignment; share condition, comparison and ABI helpers | Implemented within existing shards | Follow [interfaces](../../bootstrap/interfaces.py) when changing production modules; shards are not independent Python modules |

`scan_machine_order` builds use/def sets and positions. Scheduling permutes
rows without changing values, so only order-dependent data is rebuilt.
The integer immediate cache consumes `cdef_known`; a positive definition
on one incoming edge cannot justify nonnegative arithmetic at a join.

The optional [row trace](../../src/backend/func.py) records a half-open range,
source line and origin, actual jumps, fallthrough, call targets and spill masks.
It covers row emission, not prologues, whole-loop versioning or outlined bodies.
The next boundary is to declare helper clobbers and validate a complete fused
plan before printing. The trace is observational, not a second instruction stream.

On Linux x86_64, 24 targeted programs at O0, O2 and O3 matched expected
output with `PYADAMAS_VERIFY_IR=1`. All 72 assembly files were byte-identical
to the pre-change native compiler. Win64 checks here use the machine model.

Future source changes follow [testing](../development/testing.md): targeted
O0/O2, IR verification, `bash tests/check_size.sh`, and
`bash tools/checkall.sh --merge`; O3, native Win64 and ARM64 cross execution
remain separate acceptance items.

## Verification commands

```bash
python3.14 bootstrap/test_machine_contract.py
bash tools/checkall.sh --case float_truth_branch.py
bash tools/checkall.sh --case str_const_branch_fpslot.py
bash tools/checkall.sh --merge
```
