# Lower boundary and refactoring plan

> Status: the A–E responsibilities below have production implementations for
> the paths in section 4. This is not a full replacement of `IrMod` or a
> physical module split. Further consolidation is listed explicitly.
> Behavior fixes from the [Frontend](frontend-review.md) and
> [Backend](backend-review.md) reviews that touch Lower have already landed
> (lambda value creation at the expression site, assert message on the fail
> edge, float truth/`not`, single-definition constant publication and the
> AArch64 scalar profile); they are listed in section 1.1.

**Keep Lower, narrow its decision power.** Semantic analysis decides what the
program means and when to diagnose; representation planning decides how values
cross boundaries; Lower decides how to generate control flow and instructions
in order. Lifecycle finalization, parallel transport and optional optimization
keep separate entry points. Type queries and emission share call decisions;
the physical shard layout is not the measure of completion.

## 1. Basis

Snapshot at this revision (Linux x86_64, CPython 3.14.4; content fingerprints
use the algorithm in section 5):

| Static observation | Measurement | Engineering meaning |
|---|---:|---|
| Lower / all compiler shards | 86 / 202 | Lower is already physically sharded; 25 files have at least 1,000 lines and none exceeds 1,200 |
| Lower physical lines | 60,599 | `wc -l`; 52,063 non-blank, non-comment lines |
| Top-level functions accepting a plain `IrMod` parameter / Lower top-level functions | 1,171 / 2,304 | One parameter reaches analysis, emission and transport state; not every function mutates it |
| Direct call sites of `expr_type` / `gen_expr` | 625 / 850 | Static call sites, not dynamic evaluation counts |
| Functions calling both `expr_type` and `gen_expr` | 215 | Of these, 157 also call `e_call_rt` or `e_call_rt_void` directly |
| Functions in the strongly connected components of `expr_type` / `gen_expr` | 70 / 422 | They are not in one component; the cross-responsibility callback is what to cut |

**Important counterexample:** in the direct call graph, neither
`analyze_module` nor `expr_type` reaches `gen_expr`, `builder_record`,
`fn_alloc`, `fn_slot_new` or `fn_new_block`. An analyze-then-build-blocks
boundary already exists; the problem is not that all type inference emits IR.
The real pressure is the reverse direction: emission still uses the whole
module environment to re-decide names, targets, conversions and arguments.
The graph does not cover method calls, indirect calls or global-state reads,
so it is not a purity proof.

### 1.1 Adjacent fixes already landed

- Lambda declarations are separated from closure creation and default
  evaluation (`lambda_mode` 1/2 in
  [class_desugar.py](../../src/frontend/class_desugar.py),
  [mod.py](../../src/lower/mod.py), [expr_gen.py](../../src/lower/expr_gen.py),
  [closure.py](../../src/lower/closure.py)); see
  [lambda_eval_order.py](../../tests/run/lambda_eval_order.py).
- Assert messages are generated only in the failure block of
  [assertions.py](../../src/lower/assertions.py) `gen_assert`; see
  [try_else_assert_lazy.py](../../tests/run/try_else_assert_lazy.py).
- Float truth and `not` lower through the shared truth conversion; see
  [backend review](backend-review.md) section 2.
- `analyze_liveness` publishes literal and integer facts only for
  `def_count == 1`; see [backend review](backend-review.md) section 3.
- AArch64 scalar programs omit unobserved module metadata via
  `EmissionPolicy.scalar_profile`; see [backend review](backend-review.md)
  section 4.
- Exact mixed integer/float comparisons and related numeric rules are gated by
  `EmissionPolicy.numeric_protocol` (on for non-seed output) in
  [op_a.py](../../src/lower/op_a.py), [op_eq.py](../../src/lower/op_eq.py) and
  [expr_gen.py](../../src/lower/expr_gen.py); canonical output keeps the seed
  behavior.

### Actual production path

```text
pc_compile_file -> parse -> desugar_module -> pc_lower_module
  lower_prepare_module
    analyze_module -> declarations / imports / backfill / global layout
      / decorators / analyze_bodies
    O2+: derive private receiver layout when the closed-family proof succeeds
    build entry block and module metadata
  pc_select_transfer -> optional parallel function-body speculation
  lower_finish_module
    statements and bodies -> synthesized wrappers / thunks -> module exit
    -> capture_facts
    O2 local rewrites -> early-release fixup -> devirt -> owned / frame facts
  -> Lower direct projection, optimized IR or text comparison by target/options
```

- [compiler.py](../../src/driver/compiler.py) `pc_compile_file` enters
  `pc_lower_module` after syntactic desugaring. [cli.py](../../src/driver/cli.py)
  `cli_cmd_check` uses `cli_compile_chain` and also supports `--emit-entry`.
  Only the [standalone Checker](../../src/typecheck/main.py) `run_main` builds a
  `Checker` directly. Moving files into `typecheck` does not put them on the
  production path, and `check` must not become type-only.
- [mod2.py](../../src/lower/mod2.py) `analyze_module` runs before the entry block
  but constructs `IrMod` from the start: language facts, defaults, module
  metadata and C link parameters all pass through it. `signatures_ready` means
  a query class is reusable, not that the module is frozen.
- [interfaces.py](../../bootstrap/interfaces.py) limits which modules Lower may
  read and does not import backend or driver. [units.py](../../bootstrap/units.py)
  and [selfhost_manifest.py](../../tools/selfhost_manifest.py) must agree.
  Directories, shard groups, production logic modules and compile units are
  different concepts.

### Existing mechanisms to keep

| Existing base | Why not rewrite it |
|---|---|
| [SemanticModel, TypeContext, FunctionInfo](../../src/shared/type_rules.py) | Module-local type pools, signatures and evidence already exist; call result `call_result` and physical `abi_return` may differ |
| [BodyPlan, FunctionFacts, bind_body_plan](../../src/lower/body_analysis.py) | Analysis decides locals, captures, units and order first; emission restores a private environment before allocating physical slots |
| [Builder](../../src/lower/builder.py), [IROperands](../../src/shared/operands.py) | Unified numbering and structured operands exist; do not fall back to text re-parsing or a second instruction-class hierarchy |
| [SlotOwnership and exit actions](../../src/lower/ownership.py), [LoweringFacts](../../src/shared/facts.py) | What to do on exit and what the final frame owns are different questions; do not merge them into one `is_heap` |
| [RuntimeCatalog](../../src/shared/runtime_abi.py), [C contract probe](../../bootstrap/runtime_signatures.py) | Physical arguments, effects and layout have a source; language parameter names, defaults and return types must not be guessed back from C prototypes |

## 2. Responsibilities and remaining boundaries

| Responsibility | Current boundary or next constraint |
|---|---|
| [IrMod](../../src/lower/base.py) | Retains shared pools, functions, expression context and semantic aliases. `BodyTransport` now owns packets and worker state. Read declaration identities via `SemanticModel.function_id`, not the physical slot table. |
| [PyImportContext](../../src/lower/pymod_a.py) owns `semantic`, class registry, import results and mutable lexical stack; desugaring calls `pymod_local_source` to find and parse source for lambda annotations | Request layer provides restricted declaration queries; lexical stack belongs to the current function. Isolate this query while preserving import order and failure behavior |
| [expr_type](../../src/lower/expr_type.py) and [gen_call](../../src/lower/call_gen.py) | Share name, member, codec, class constructor and numeric builtin decisions. Receiver adapters still handle class methods, shadowing slots and imported bindings. |
| [Argument plans](../../src/lower/arg_plan.py) | Static functions, methods and imported signatures share ordered segments. Receiver offsets, default sources and runtime merge checks stay in their own adapters. |
| [Conversion](../../src/lower/conversion.py) and [execution](../../src/lower/base_a.py) | Pure alias, numeric and dynamic conversion rules return decisions; execution manages vregs, ownership and diagnostics. [gen_expr](../../src/lower/expr_gen.py) restores expected type and expression fallback line on normal return. |
| [Receiver planning](../../src/lower/op_method_a.py) | [Module analysis](../../src/lower/mod2.py) resolves loop holes identically at O0 and O2. Only after analysis may a guarded family specialize the emission environment and physical global types. |
| [Builtin method wrappers](../../src/lower/op_method_a.py) | Reserve an id before executing `WrapperRequest` in an isolated lexical context, then restore the caller even on a failed synthetic body. |
| [Transport](../../src/lower/transport.py) and [driver](../../src/driver/cli.py) | Lower owns eligibility, lane assignment, selected emission, the packet codec and staged publication. The driver owns processes, files, error recovery and cleanup. |
| [Finalize](../../src/lower/mod2.py) | `lower_finish_module` completes synthesized functions, the entry tail and metadata, optionally specializes at O2+, then always invokes `lower_finalize_module`. |

## 3. Target architecture: shared facts, local plans on demand

```text
request options, target capabilities, declaration providers     RuntimeCatalog / layout
              |                                                          |
source -> Parser -> syntax desugar -> declarations and semantic analysis
         -> ModuleFacts + BodyPlan
              |                                                          |
     flow-sensitive queries + use site -> local plan <- representation rules
              |
     CFG / exceptions / suspension / evaluation order
              v
   FunctionDraft -> deterministic module merge -> Finalize
              v
   LoweredModule = instructions + complete facts
   +-- O0 direct projection (when eligible)
   +-- IRModule -> optional optimization -> target projection
   +-- text serialization / oracle comparison
```

### 3.1 State and write permission

| Proposed object | Who writes, when it ends | Must not carry |
|---|---|---|
| `CompileRequest` | Created by Driver; target, compatibility policy and diagnostic sink per request | Previous module inference, mutable function environment |
| `ModuleAnalysis` -> `ModuleFacts` | Analyzer registers bindings, classes, declarations, backfills evidence and publishes `BodyPlan`; seals declarations and link needs at end | vregs, blocks, temporary roots, worker file descriptors |
| `FlowView` | Per-function/branch; current bindings, narrowing, class/comprehension scopes and expected type; merges keep only provable facts | Writes back to `FunctionFacts`, borrowed mutable scope stacks |
| `ExprPlan` / `CallPlan` / `ConversionPlan` | One use site decides; cache only expensive or multi-consumer decisions | Concrete vregs, absolute addresses, already-evaluated argument expressions |
| `FunctionDraft` | Current emitter writes `IrFn`, blocks, slots, temporary roots, cleanup stack, local pool and relocations | Other function signatures, final module numbering |
| `ModuleAssembly` -> `LoweredModule` | Single merger assigns final ids by declaration and first-use order; finalizer completes ownership and frame, then read-only | Instructions that need AST lookup to explain, facts only available from the previous process |
| `WorkerPacket` | Transport codec only; discard whole batch on failure | Persistent type ids, keys identified by in-process object addresses |

**What is frozen is the semantic promise, not every cache write.** Keep
module-local type interning; queries may add derived caches but must not
rewrite published signatures or change diagnostics. Synthesized functions use
a separate append table and do not move original declaration indices. Type ids
are module-local; function indices, signature-table indices, global slots and
emitted numbers must not share an unlabeled integer.

### 3.2 Separate decision, evaluation and emission

```text
resolve_call(facts, scope, site)  -> target class, declaration identity, language result, signature source
plan_binding(target, segments)    -> ordered evaluation/expansion/merge/check actions, parameter map
plan_boundary(src, dst, use)      -> keep / convert / runtime guard / reject, with reason
emit_call(builder, plan, values)  -> physical args, call.*, result representation and cleanup duties
```

- Resolvers read facts only; they do not allocate slots, evaluate source
  expressions, or call `unsup` to swallow catchable exceptions. Return values
  distinguish not-applicable, selected target, compile-time reject and
  must-raise-at-step. A selected target never falls back to another binder.
- Plans record semantic evaluation order, not ABI order; evaluate target and
  receiver once; expand `*`/`**` segments; default values record where to read
  from rather than re-executing the defining expression. For runtime-known keys
  or lengths, emit check steps instead of forcing static binding. Preserve
  early exits, exceptions and temporary lifetimes.
- Language signatures come from declarations, import interfaces and builtin
  rules; physical calls come from the runtime catalog. `e_call_rt` already
  calls `runtime_check_call`, but that check is not a full signature proof for
  unknown entries. Modeled targets may require a catalog hit; others keep
  unknown effects conservatively and are registered separately.
- Use the binary result cache in [body_analysis.py](../../src/lower/body_analysis.py)
  as a small query example. Call decisions must distinguish declaration
  identity, scope version, narrowed receiver/argument types, expected types and
  compatibility policy; early probes and final results stay separate. Never
  key globally by variable name, line number or AST node alone.
- `EmissionPolicy` seed compatibility and optimization level are two axes.
  Keep canonical output; gradually remove diagnostic state such as `fail_line`
  from policy. When types are unknown, follow the current contract into the
  dynamic lane or reject; do not add an interpreter, JIT or dynamic fallback.

### 3.3 Three boundary examples

**Pilot: `"abc".encode(errors=err_arg(), encoding=enc_arg())`.**
[sequence_ops.py](../../src/lower/sequence_ops.py) computes a `CodecPlan` with
ordered source nodes, destination slots and separate unsupported-syntax and
catchable binding errors. It never evaluates expressions or interns errors.
The emitter evaluates the receiver, then `err_arg`, then `enc_arg`. It puts
the resulting registers in `encoding, errors` order only for the runtime
call. The constructor consumes the type observed while emitting its source.
See [bytes_codec_eval_order.py](../../tests/run/bytes_codec_eval_order.py)
and [bytes_codec_matrix.py](../../tests/run/bytes_codec_matrix.py).

**Counterexample: binding cannot be simplified to evaluate all arguments first.**
[star_argument_order.py](../../tests/run/star_argument_order.py)
`positional(*first, change(first))` must snapshot expanded values before the
list changes; [call_keyword_conflicts.py](../../tests/run/call_keyword_conflicts.py)
stops at different points for `f(**x, a=mark(1), b=mark(2))` and
`f(a=1, **x, b=later())`. [call_b.py](../../src/lower/call_b.py)
`invalid_static_call` / `merge_keywords` already handle partial error timing.
Plans keep segment boundaries, check points and root protection; catchable
`TypeError` must not become compile failure.

**Comparison and conversion are different.**
[op_a.py](../../src/lower/op_a.py) chooses signed, unsigned, big-int and float
paths; [op_method.py](../../src/lower/op_method.py) and
[op_eq.py](../../src/lower/op_eq.py) use their own encodings. Share the
decision of which domain is compared, reflection and NaN unordered state, then
project per operation. Do not substitute ordinary assignment promotion for
equality, and do not swap evaluation order for reflected comparisons.
Container declarations, mutable aliases and dynamic writes follow the
[container boundary matrix](../reference/container-boundary.md).

### 3.4 Core Lower work and finalize order

Lower keeps short-circuit, branches, loops, exception edges, `finally`, context
managers, suspension/resume and RC operations driven by the plan. Generators
and coroutines share `BodyPlan` but keep separate state machines; the function
emitter manages live values, handlers and resume entries across suspension.
Finalize uses named steps in
`lower_finish_module`, preserving this partial order and existing skip
conditions:

```text
entry and synthesized functions complete -> module exit -> capture stable metadata
  -> [O2+: str_iadd -> optional list_suffix -> readonly borrow]
  -> fixup_early_releases -> devirt_irmod -> lower_owned_facts -> lower_frame_facts
  -> verify and publish
```

`devirt_irmod` is currently called at O0 too and must not become opt-only when
moved; it still has its own applicability conditions. Borrow changes invalidate
exit actions and owned bits; changing slots, vregs, pools or CFG requires
re-validating dynamic tags, relocations, edges and related analyses. Read-only
parameters keep register holes; borrowed temporaries do not create holes. Do
not use identical text IR as a substitute for these checks.

### 3.5 Keep multiple projections, not multiple semantics

AArch64 may request target-independent `IRModule` even without optimization
([base.py](../../src/driver/base.py)); x86 can project directly. Keep
[irfast.py](../../src/driver/irfast.py) and
[structured operands](../../src/shared/operands.py); do not force O0 to build
the full optimization IR first. `Rec` `local_*` are Lower-private checks, not
public operands; ordinary `vcall` and `vcall.static` receiver rules must not be
deduplicated together.

The existing [worker](../../src/driver/cli.py) re-enters module statement
traversal per lane on eligible O0 direct projection; the
[packet](../../src/lower/transport.py) carries hidden slots, types, ownership,
literals and eager/lazy flags. In the long run only proven-independent
function bodies are scheduled; module top-level defaults, decorators, class
bodies and global initialization still commit in source order. Relocate local
pools before readable spelling; number dynamic sites, synthesized functions
and constants in the established order. On missing/duplicate/out-of-range
packets or incomplete context, discard speculation and rerun serially; never
publish half.

## 4. Implementation order and exit conditions

Each batch changes the owner of one decision; pure migration and behavior
fixes stay separate. Establish boundaries inside the current logic modules
first; split production modules only after they are stable.

| Batch | Independently deliverable action | Must prove before merge |
|---|---|---|
| A. Baseline | Add read-only decision tracing and dependency checks; extract named finalize steps without changing order | Current output and diagnostics unchanged; analysis cannot reach emission primitives; `BodyPlan` unchanged by emission |
| B. Single-family pilot | Implement the codec shape plan first; old emitter remains the only executor, compare static decisions, then switch and delete old checks | Same side-effect sequence for normal, out-of-order keyword, bad argument and exception cases. Do not evaluate twice for dual runs |
| C. Consolidate calls | Plain functions -> bound methods -> imported functions/classes -> special builtins. Unify target and segments first, then conversion; keep dynamic/FFI executors separate | Result type and target of a migrated call come from one plan; closure defaults, shadowing, decorators and catchable errors do not drift |
| D. Narrow mutable state | `IrMod` becomes a compatibility shell; read `ModuleFacts`, use `FlowView` and function-private builders; extract wrapper requests | Interleaved compilation of two modules, same-name nested definitions and recompilation after exceptions stay isolated; worker state is not read through `IrMod` for semantics |
| E. Finalize and handoff | Separate mandatory finalize from optional specialization, wrap packet protocol, isolate parallel execution and deterministic merge | O0/O2 acceptance and behavior agree; serial/parallel, immediate/deferred and memory/text projections agree; frames and RC verified separately |
| F. Physical boundaries | Move `semantic`, `planning`, `lower`, `finalize`, `transport` along stable interfaces; shared layer holds only multi-party data and rules | New cross-module bare names have one provider, no init cycles; seed, bootstrap and platform acceptance pass before removing compatibility entries |

Only the paths below are migrated; the table above also describes longer-term goals.

- **A:** [ReentrantLowerTests](../../bootstrap/test_build.py) traces real finalize
  calls and checks direct-call reachability from analysis and pure plans.
  This test does not claim to resolve Python method or indirect calls.
- **B:** The legacy combined codec binder is gone. Both analysis and emission
  compute the same shape on demand. No vreg or global AST cache crosses scopes.
- **C:** [Member lookup](../../src/lower/pymod_dispatch.py) resolves native
  before Python imports, preserving recognized non-callable errors. The
  [name resolver](../../src/lower/call2.py) consumes the declaration identity
  published by [SemanticModel](../../src/shared/type_rules.py) and the current
  lexical environment. Physical local slots can still shadow a declaration.
  Dynamic calls and FFI retain their own execution and conversion rules.
  [ConstructorTarget](../../src/lower/call_c.py) classifies local classes,
  enums, flat exception factories and imported layouts. A forward reference
  can supply a result type before a physical constructor exists. Earlier
  imported aliases and classmethod receivers retain their own dispatch order.
  [NumericCallPlan](../../src/lower/expr_a.py) separates the result of `pow`,
  `round` and `abs` from their runtime representation. Three scalar arguments
  to `pow` are evaluated before widening; big operands convert in source order.
  `operator.abs` shares the executor, not the builtin’s argument restrictions.
  [UnaryTarget](../../src/lower/op_a.py) resolves the result and slot together.
  The [emitter](../../src/lower/op.py) can consume a node or an existing value
  without repeating lookup. Imported class traversal still rejects cyclic bases.
- **D:** [body_flow_view](../../src/lower/body_analysis.py) creates a private
  environment from `FunctionFacts`. Captures, cells, parameter names and
  mutable import symbols are copied before physical binding. A failed normal
  lowering discards the module. `IrMod` remains the compatibility owner for
  the current expression context, builders and declaration tables; not every
  former caller has migrated to a narrow view.
  In [obj_dispatch.py](../../bench/realistic/obj_dispatch.py), `analyze_module`
  now reports `list[unknown]` and `unknown` at both levels. The O2 emission
  view alone uses `list[Shape]` and `Shape`. An escaping list alias prevents
  the specialization. The codegen tests require both `vsum_loop` and `vsum_slow`.
- **E:** `lower_body_lanes` refuses declared-global writes before forking.
  `lower_publish_bodies` validates frame delimiters, worker assignment and
  index coverage in a private array before publication. Body metadata and
  instruction validation still occur in the eager/deferred decoders. The
  serial walk preserves declaration order. `lower_specialize_module` is
  optional; early releases, devirtualization, ownership and frames are not.
- **F:** No new production module or ABI. The new shards use the existing
  Lower manifest group, layout mapping and unit planner.

Verification: the pre-change and rebuilt native compilers produced identical
assembly for 32 constructor, numeric and dispatch programs at O0 and O2 (64 comparisons). Both
levels also matched the expected outputs with `PYADAMAS_VERIFY_IR=1`.
The native parallel test asserted real worker traces for 2, 3 and 4 workers,
compared serial output, and exercised deferred projection and global fallback.

Remaining dependency checks: `semantic`
holds no `IrFn` and does not call builders; `planning` does not call
`gen_expr` or allocate physical slots; `emit` does not read files or decide
import search; `finalize` does not re-interpret AST; `transport` does not
judge types; `opt/backend` does not read `Env` back. Check newly migrated
entry points and transitive calls first; list historical exceptions
explicitly. Shards cannot be imported alone; new shards update
[compiler_layout.py](../../tools/compiler_layout.py),
[selfhost_manifest.py](../../tools/selfhost_manifest.py),
[interfaces.py](../../bootstrap/interfaces.py) and
[units.py](../../bootstrap/units.py) together.

### Acceptance and stop conditions

- **Structure:** reuse the bootstrap tests in
  [test_build.py](../../bootstrap/test_build.py):
  `test_body_facts_are_ready_before_ir`, `test_semantic_model_state_isolation`,
  `test_runtime_contract_against_c`, `test_slot_ownership_transitions`,
  `test_packet_projection_without_text_decoders`. Negative assertions: a
  plan stage that touches register allocation, RC emission or argument
  evaluation must fail; a migrated emitter must not re-resolve the same target.
- **Observable semantics:** cover
  [call_binding_errors.py](../../tests/run/call_binding_errors.py),
  [closure_binding.py](../../tests/run/closure_binding.py),
  [container_alias_values.py](../../tests/run/container_alias_values.py),
  [exc_binding_cleanup.py](../../tests/run/exc_binding_cleanup.py),
  [generator_frame_binding.py](../../tests/run/generator_frame_binding.py) and
  [async_frame_binding.py](../../tests/run/async_frame_binding.py). Compare
  acceptance, error stage/location, evaluation logs, results and destruction
  order. Static failures go through the compile suite, not only successful
  programs.
- **Handoff:** pure moves compare canonical text and structured projection for
  the same configuration; different optimization levels compare behavior, not
  literal IR. Use `PYADAMAS_VERIFY_IR=1` and also compare slot history, borrows,
  early-release sets, frame scan bits and generator metadata. Serial/parallel
  checks must prove the parallel path was hit, not treat fallback as pass.
- **Cost:** same machine, seed, target and input; record cold bootstrap, O0/O2
  frontend and Lower time, peak RSS and artifact size separately for bootstrap,
  call-heavy, container and coroutine programs. Do not promise speedups before
  measuring; `stats_out` `lu` in [compiler.py](../../src/driver/compiler.py)
  also includes optimization time up to `t2`.
- **Gate:** after source changes run `bash tests/check_size.sh` and relevant
  cases; before merge run `bash tools/checkall.sh --merge` per
  [testing](../development/testing.md). Use release only when a fixed-point
  proof is needed; verify Win64 after target ABI changes. Stop and roll back
  the family on silent differences, timing changes, missing frame facts or
  unexplained cost regressions.

### Not recommended now

1. Splitting only by directory while callers still pass `IrMod` and read
   everything from it.
2. Making the standalone Checker unconditionally traverse again; extract
   genuinely shared rules and keep its diagnostic policy separate.
3. Introducing a full typed AST, HIR or another SSA layer at once. Existing
   semantic model, function plans and structured IR suffice unless multiple
   stages keep needing the same cross-statement semantics and data supports it.
4. Optimizing for fewer files or recursive components. The completion
   criterion is one decision site per new language rule; queries and emission
   cannot pick different targets; the backend needs no source-level
   environment; each boundary is independently verifiable after compatibility
   paths are removed.

## 5. Measurement method

Run from the repository root with `python3.14 -BIS`. Physical counts use the
current worktree; logical counts concatenate the manifest groups without
importing shards. The call graph counts only direct `ast.Name` calls and does
not resolve aliases, shadowing or reachability. Fingerprints distinguish
parallel worktree revisions.

```python
from pathlib import Path
import ast, hashlib, sys
sys.path.insert(0, "tools")
import selfhost_manifest as manifest
from collections import Counter

paths = sorted(Path("src").rglob("*.py"))
for files in (paths, [p for p in paths if p.parts[1] == "lower"]):
    h = hashlib.sha256()
    physical = code = large = 0
    for p in files:
        data = p.read_bytes()
        h.update(str(p).encode() + bytes([0]) + data + bytes([0]))
        n = data.count(b"\n")
        physical += n
        large += n >= 1000
        code += sum(bool(s.strip()) and not s.strip().startswith(b"#") for s in data.split(b"\n"))
    print(len(files), physical, code, large, h.hexdigest()[:16])

root = ast.parse(manifest.group_text("lower", standalone=False))
fn = {f.name: f for f in root.body if isinstance(f, ast.FunctionDef)}
calls = {k: Counter(c.func.id for c in ast.walk(f) if isinstance(c, ast.Call)
                    and isinstance(c.func, ast.Name)) for k, f in fn.items()}
print(len(fn), sum(any(isinstance(a.annotation, ast.Name) and a.annotation.id == "IrMod"
                       for a in f.args.args) for f in fn.values()))
print([sum(v[n] for v in calls.values()) for n in ("expr_type", "gen_expr")])
both = [v for v in calls.values() if v["expr_type"] and v["gen_expr"]]
print(len(both), sum(bool(v["e_call_rt"] or v["e_call_rt_void"]) for v in both))

def reach(start, reverse=False):
    seen = {start}
    while True:
        extra = ({x for x in fn if seen.intersection(calls[x])} if reverse else
                 {y for x in seen for y in calls[x] if y in fn})
        if extra <= seen:
            return seen
        seen.update(extra)

for name in ("expr_type", "gen_expr", "analyze_module"):
    r = reach(name)
    print(name, len(r & reach(name, True)),
          r & {"builder_record", "fn_slot_new", "fn_new_block", "fn_alloc", "gen_expr"})
```
