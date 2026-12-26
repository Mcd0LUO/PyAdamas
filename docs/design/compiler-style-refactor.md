# Compiler Style Refactoring

This note summarizes structural refactoring of the compiler sources, automated
source rewriting, and measured effects on compile time and artifact size. All
numbers are from actual measurements on Linux x86-64 (Xeon Gold 6252, Release,
pinned CPU, single job, program cache disabled, alternating AB/BA pairs). They
are not claims about runtime performance of generated programs.

## Structural improvements

- Long top-level functions were split into helpers: for example `gen_assign_to`
  248 -> 23 lines, `gen_print` 226 -> 38, `gen_call_rt` 245 -> 34,
  `ir_emit_text` 57 -> 32. The longest function (`spill_across_suspends`, 294
  lines) is unchanged.
- Boolean return annotations were normalized across the compiler: predicates
  that only produce truth values return `bool`; functions whose results are
  accumulated, converted to integers, printed, or forwarded keep integer types.
  `tools/audit_int_predicates.py --list` lists remaining zero/one integer
  candidates so future changes do not rely on literal-value heuristics.
- Name/attribute checks share `is_name_expr` / `is_attribute_expr`;
  `container_shape` shares bare-container and parameter-shape checks; inference
  facts are grouped into `IrMod`.
- Automated rewriting (`tools/modernize_compiler.py`) applies rule groups
  (`flag`, `loop`, `iterate`, `affix`, `predicate`, `clear`, `member`, `truth`)
  with preview by default. It converts local truth flags, stable-length loops,
  and simple conditions; rules and limits are documented in
  [src/README.md](../../src/README.md). Always review the diff before `--write`.

## Measured effects

Measurements used 10 representative `tests/run` files compiled to assembly at
`-O0` and `-O2`, 16 interleaved pairs per batch, and a full L5 self-build for
selected comparisons. Generated assembly was byte-identical across compared
versions in all batches.

| Change | O0 compile time | O2 compile time | Artifact size |
|---|---|---|---|
| Function splitting and style cleanup | no stable change | no stable change | ~49.89 MB -> ~49.84 MB |
| Boolean interface migration | +0.28% median (32 pairs) | +0.34% median (32 pairs) | -4,104 bytes |
| Optimizer/IR/lower bool + shared predicates | -0.58% median | -3.54% median (32/32 faster) | ~49.83 MB -> ~49.66 MB |
| Generator/container/driver cleanup | no stable change | no stable change | -21 KB |
| Automated rule batch (flags/loops/iterate/affix/predicate) | -4.11% median (28/32 faster) | -3.75% median (32/32 faster) | ~49.64 MB -> ~49.54 MB |
| Condition simplification batch | +4.91% median (small sample) | -3.85% median | assembly identical |

Notes:

- Batch effects cannot be attributed to a single rule; rules interact (for
  example `predicate` alone rewrites 85 sites while the combined run rewrites
  81). Isolated re-measurement showed only small fluctuations (about +/-1%)
  except the combined automated rewrite batches.
- Early peak-RSS increases were traced to differing executable load paths, not
  to the source rewrites; controlled runs using equal-length paths in one
  temporary directory showed no stable RSS regression.
- A condition-simplification rewrite (`len(vs) > 0` -> `vs` inside compound
  conditions) exposed a lowering bug in short-circuit `and`/`or` branches; the
  bug was fixed in lowering, but explicit length checks remain required when
  compiling with the repository seed.
- Compile-time improvements here are not program runtime improvements, and
  results apply only to the measured inputs and batches.
