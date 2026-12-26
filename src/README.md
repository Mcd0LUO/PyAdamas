# PyAdamas Compiler Sources

The PyAdamas compiler is self-hosted: `src/` contains responsibility-named
shards that are concatenated into one namespace in manifest order. Shards are
not standalone Python modules. This document describes the contracts between
stages, the handoffs that cross them, and the conventions for changing the
compiler. For the overall pipeline and source layout, see
[architecture.md](../docs/design/architecture.md).

## Module boundaries and lifecycle

Production self-hosting compiles logical modules according to the
[import contract](../bootstrap/interfaces.py). When adding a bare name across
modules, state the consumer and the single provider; function bodies may
recurse, but initialization dependencies must not form cycles. Do not reorder
files to fix a missing import. The frontend still imports with explicit `from`
and handles name conflicts. Historical shards within one logical module may span
a class body; shards are not independent Python modules.

- [shared/facts.py](shared/facts.py) only carries data and representation rules
  across stages. Lower must not call back into the driver or backend, and the
  optimizer must not directly set Lower modes.
- The [builder](lower/builder.py) allocates blocks, registers, and slots
  uniformly. Synthetic paths such as suspend/resume must also call `fn_alloc` so
  register numbering, types, and non-negative markers stay aligned.
- `IrFn.ownership` records slots taking a reference, dynamic sources, explicit
  borrows, optimized borrows, and written parameters. Distinguish
  [exit actions from final frames](lower/ownership.py): read-only parameters
  need to keep register holes, while borrowed temporary slots do not. Validate
  records before parallel restore and frame generation; do not extend the slot
  table directly.
- The [IR verifier](ir/verify.py) checks unoptimized Lower output, optimizer
  pipeline input, and each pass output when `PYADAMAS_VERIFY_IR=1`. Use
  `ir_replace_blocks` to replace block sequences and `ir_append_block` to
  append; transformations still remap edges. Explicit slots and parameter
  summaries do not prove anything about indirect calls or arbitrary heap
  aliasing.

## Compilation requests and the semantic model

- [BuildContext](driver/base.py) spans the entry point and the entire import
  chain. Both the modern CLI and the legacy bootstrap entry explicitly pass
  `OptOptions`; the last explicit tier wins. The stdlib root is resolved once
  when the request is created and reused for interface extraction, dependency
  lookup, cache keys, and linking.
- [analyze_module](lower/mod2.py) completes module declarations, signature
  inference, decorator analysis, and
  [body analysis](lower/body_analysis.py) before the entry basic block is
  created. Early async-return and yield probes use a temporary environment;
  they run before parameter backfill and cannot replace final results.
- [SemanticModel](shared/type_rules.py) exclusively owns the type pool,
  function names and signatures, binding indices, parameter evidence, local
  type backfill, and comprehension/match scopes. Type IDs are valid only within
  the current module. Function indices start at 1, global slots at 0; on
  duplicate names keep the first entry and count it. Temporary global inference
  must replace indices when it ends; later synthesized functions only append.
- `CDeclarations` holds the current module's C aliases, declaration records,
  and struct/union layouts. Nested layouts are not published half-built when
  dependencies are missing; cache probes only collect declaration content and
  link parameters, without overwriting semantic tables.
- `LoweringFacts` holds language options and type tags. Field inference uses the
  imported context's return type ID before full function signatures are
  generated; tuple element queries return an independent list, and inference
  must not modify resident nodes.
- Call expression results are queried through `call_type`, while ABI return
  types are stored separately. Generator refinement and no-return functions can
  make the two differ. Formatting temporary signatures must not rewrite
  declarations. Held type IDs must not be compared across modules or written to
  persistent caches.
- [ClassRegistry](lower/base.py) belongs to the current module's import context.
  Forward declarations and completed layouts are registered separately, and
  method slots are reserved by the defining module's numbering. Rebuild indices
  after field reordering; MRO-expanded method lookup keeps first-entry
  precedence. `super()` reads the receiver type from the current lexical
  environment.
- Ordinary functions, methods, generators, and coroutines share `BodyPlan`.
  `FunctionFacts` copies local names, annotations, and `global` declarations,
  storing only module-local IDs for types. The declaration phase publishes
  determinable global types first, then analyzes subsequent functions. Nested
  functions are associated by declaration identity, not by short name alone.
- [Closure analysis](lower/closure.py) determines captures and cell order in the
  parent scope. Emission restores a private environment from the plan and
  allocates actual slots according to the plan; exception binding cleanup,
  pattern matching, and control-flow narrowing must not rewrite the snapshot.
- Expressions are queried in the current scope. After signatures are finalized,
  binary operations reuse results by operator and the two operand type IDs;
  re-query when dynamic narrowing changes operand types. Fixed- and
  variable-length tuple attributes are computed when the type is interned, and
  only valid constant indices into fixed-length tuples can omit bounds checks.
- Exit-release sites, dynamic call numbering, and boxing records belong to the
  current module; suspend handler snapshots belong to the current function.
  Independent comparison tools generate both memory and text representations
  from the `lower_result` return value instead of reading the process's most
  recent result.

## Structured IR handoff

- [IROperands](shared/operands.py) distinguishes slots, globals, functions,
  constant pools, branches, methods, classes, frames, and offsets. Numbers keep
  their original literal spelling; the backend converts them to target
  representation later. `uses` stores virtual registers in read order, allows
  duplicates, and excludes definitions.
- The [Lower builder](lower/builder.py) and [optimizer](ir/model.py) share
  `operand_args`, which generates compatible spelling from `uses` and
  `IROperands`. Ordinary instructions, patches, and suspend frames are sealed
  with `rec_seal`; `rec_sync` only checks that the text was not rewritten
  separately and does not decode.
- [Parallel function packets](lower/mod.py): each record carries an opcode, a
  target register, a placeholder prefix, a type, a source line, a read vector,
  and two fields interpreted by opcode. Worker threads explicitly mark whether
  early materialization is needed. Eager and deferred unpacking share
  `lower_packet_blocks`, which relocates literal IDs first and then generates
  readable spelling. Packets are an in-process transport format, not persistent
  IR.
- Optimization passes construct instructions with `ir_make`, `ir_set_jump`,
  `ir_set_branch`, `ir_set_number`, and similar interfaces. After renumbering,
  call `ir_inst_rebuild` instead of reading back parameter text; clones
  independently copy the read vector and operands and do not inherit old index
  guards. `PYADAMAS_VERIFY_IR=1` additionally decodes from compatible spelling
  and cross-checks fields.
- The [driver](driver/irfast.py) projects in-memory records directly to the
  backend; explicitly exported IR does not need to be read back. Setting
  `PYADAMAS_IR_HANDOFF=0` switches to the x86 text comparison path. A normal
  virtual call's receiver also appears among the actual arguments, while a
  static virtual call's receiver only participates in lookup; projection must
  not deduplicate uniformly.

## Optimization and target emission

- [PassManager](opt/registry.py) schedules single passes, explicit chains, and
  the default pipeline uniformly. Each pipeline owns its own
  [AnalysisManager](ir/analysis.py), provided to the module only during
  dispatch. A pass that did not change the IR can reuse existing analyses; a
  pass that only changed values and explicitly preserved control flow drops
  slot, use-def, liveness, and call summary caches, while other transforms and
  abnormal exits invalidate all caches. Interleaved managers check snapshots
  against the module version.
- After rewriting inside a pass, call `invalidate_values()` or `invalidate()`
  before further queries. Algorithms that need changed counts, such as DCE, copy
  shared results. CFG caches are keyed by function identity and the set of
  non-returning functions, and are not mixed with the verifier's exception
  landing points.
- [Data flow](ir/flow.py) uses 64-bit-grouped dominator sets and register
  liveness iterating blocks in reverse. `ir_dominates(dom, d, b)` checks whether
  `d` dominates `b`. LICM and loop versioning merge backedges by header block;
  transforms that need the first backedge only share the reverse closure
  algorithm.
- The [call graph](ir/calls.py) identifies mutual recursion with iterative
  strongly connected components and propagates write, unknown-call, and
  exception summaries along reverse call edges. Inlining keeps resolvable
  indirect edges and does not mix them with the direct call graph. Container
  shape analysis additionally checks write types on top of the conservative
  write summary; unknown sources do not prove non-aliasing.
- Diagnostics: `PYADAMAS_TRACE_ANALYSES=1` records each pass's analysis
  dependencies, preserved scope, build and hit counts in the optimization
  report; `PYADAMAS_RECOMPUTE_ANALYSES=1` disables analysis cache hits. Compare
  outputs using the same source and optimization options; diagnostic logs are
  not required to match. Combine with `PYADAMAS_VERIFY_IR=1` to check IR after
  each pass.
- After optimization, the driver dispatches via `pc_emit_target`. x86 keeps the
  existing fast handoff and parallel emission; [AArch64](backend/aarch64.py)
  uses structured IR directly. Both backends share [TargetABI](backend/abi.py)
  and scalar argument classification via `classify_args_abi`; the instruction
  set is not inferred from the ELF/COFF format.

### Scalar SSA

- On x86-64, the `-O2` pipeline runs `scalar_ssa` last. Disable the default pass
  with `PYADAMAS_SCALAR_SSA=0`, or debug it alone with `--opt=scalar_ssa`;
  explicit chains only allow it at the end. `--opt-report` shows counts of
  promoted slots, merge nodes, and split edges.
- [Scalar promotion](ir/scalar.py) chooses `int` / `bool` per slot in mixed
  functions. Slots that are not address-taken, do not escape, and have no
  implicit write-back can be promoted across ordinary calls and container
  operations. Parameters, slots that may be read before being written, slots
  with ownership or dynamic tags, and slots with inconsistent types stay in
  memory.
- In mixed functions, if a slot participates in a natural loop, its full
  read/write flow is kept for machine optimization to recognize. Functions with
  dictionary implicit results, index guards, exceptions, suspends, closure
  environments, unreachable blocks, existing multiple definitions, or more than
  512 blocks or 512 slots are still skipped entirely.
- [Merge simplification](ir/phi_simplify.py) iteratively removes all nodes whose
  non-self inputs are identical. Besides checking dominance, verification
  traces back from original slot reads and merge inputs to the last write,
  preventing replacement with a dominating but stale value.
- [Dominance frontiers](ir/frontier.py) place merge values based on definition
  blocks and slot liveness. The temporary plan records inputs per predecessor
  and checks dominance within the instruction and at predecessor ends.
  Out-of-SSA splits critical edges; [parallel copies](ir/copies.py) break cycles
  with temporary registers, and independent symbolic execution checks copy
  results. Final IR contains only existing opcodes; multi-defined x86 values
  keep separate stack locations.

### Reference ownership and escape

- [Reference analysis](ir/ownership.py) distinguishes definition sources (owned,
  borrowed, resident, unknown) and use effects (read, write, capture, consume).
  `mov` propagates the source but does not add an owned share. Only distinct
  fresh allocation roots prove non-aliasing; unknown roots are always
  conservative.
- Possible effects are propagated backward between registers, slots, and
  actual/formal arguments of direct calls. Results are aggregated per function
  and module, taking the union across blocks, recursion, and multiple call
  paths; unknown calls are treated as all effects. This does not prove that any
  two heap fields are disjoint.
- Lower produces reference operations; [RC optimization](opt/rc.py) first
  generates a deletion plan within safe intervals of the same block, then
  rewrites instructions. Resident references rely on a unique definition and
  the intersection of all predecessors. Address-taken slots and slots with
  implicit write-back cannot regain a resident proof from a single zero write.
- `--opt=scalar_replace` runs [fixed-length integer tuple
  replacement](ir/replace.py) independently. A construction is eliminated only
  when all observers are proven constant projections or matching temporary
  registrations. Direct calls additionally require verifying the complete
  read-only leaf function body, argument types, index ranges, and call-frame
  observability.
- Strict verification enters exception landing points with the `eh.begin`
  state and checks handler/RC watermark mixing, definite double releases, and
  wrapper passing. [Fresh-allocation checking](ir/rc_verify.py) tracks double
  `take` / `dec` across non-loop allocations and `mov` aliases, keeping only
  facts that are certain at merge points. No inference is made on published
  references, count overflow, or unsupported exception/suspend control flow.

### Runtime ABI contract

- The [catalog](shared/runtime_abi.py) is indexed by symbol. `RT_PROTOTYPES`
  shares read-only descriptions with no special effect by signature;
  `RT_GENERIC` holds generic entries with special effects or protocols; the two
  merge into `RUNTIME_ABI.generic`. Symbol identity is the index key; unknown
  entries are detected by `arity < 0`; `RT_SPECIAL` registers special entries
  and physical variants. When adding an entry, first declare it in the
  [C header](../runtime/rt_internal.h), then register return and parameter
  categories: `p` pointer, `i` integer, `f` float, `d` double-word dynamic
  value, `v` no return value. `v` is not `noreturn`.
- Input effects are described by position: read, read-write, capture, transfer.
  Parameters with omitted effects are treated as unknown; an ordinary prototype
  cannot prove the call is pure or non-allocating. `throw` may throw, `stop`
  throws and does not return, `exit` exits the process, `normal` does not throw.
  Conditional rethrow keeps the normal successor; the legacy constructor's
  `cleanup_tail` keeps only cleanup records unreachable in canonical IR.
- Lower, strict IR verification, and machine selection check logical argument
  counts. The emitter supplies out-parameter slot addresses for dictionary
  probes; dynamic double-word returns use a separate `_t` prototype. Machine
  verification also checks float arguments, Win64 shadow space, and hidden
  return buffers. Native module prefix gateways and external C calls continue
  to use their own signature rules.
- In the [layout](shared/runtime_layout.py), object offsets are in bytes and
  frame record indices in machine words. The low two bits of a root address
  distinguish unknown values from borrow-only scanned slots. An empty bitmap
  means scanning the entire temporary area; a non-empty bitmap must cover all
  potential pointer positions from static, deletion-preserved, and
  inline-appended entries.
- [Build tests](../bootstrap/test_build.py) cross-check actual definitions,
  header declarations, the catalog, versions, and offsets against a
  [host C probe](../bootstrap/runtime_signatures.py). The check happens at
  source acceptance time, not as load-time negotiation against an arbitrary
  precompiled runtime.

## Style and review conventions

- Use `match/case` for mutually exclusive dispatch on the same value (for
  example `cli_main`), and tables for pure mappings (for example
  `AUGMENTED_OPERATORS`). Handlers that need ordered attempts keep early returns
  and make the no-match behavior explicit.
- Use `for` for sequential traversal and `enumerate` only when an index is
  needed. Keep an explicit cursor when the loop body mutates the collection
  being processed or skips elements. Use `in` for membership and `startswith` /
  `endswith` for prefix/suffix checks.
- New predicates should return `bool`; do not turn indices, tri-state values,
  ownership, or ABI tags into booleans. Name by responsibility and avoid
  numbered temporary variables. Organize data produced and consumed together as
  records, such as `ChildCaps`.
- When splitting functions, let the entry point show evaluation and cleanup
  order. Comments explain why something cannot be reordered and which paths
  need compatibility, not commit history. Self-hosted sources must compile with
  both the repository seed and the current compiler.
- Name physical files by responsibility and keep the logical concatenation IDs.
  For example, `lower/bindings.py` handles scope annotation, loop binding, and
  deletion and corresponds to `lower_stmt_z.py`. Check layout mappings and path
  references before moving; verify the split contract after moving.
- `R43-SPLIT-HEADER` / `R39-SPLIT-HEADER` are contract markers matched exactly
  by the split check; do not clean them up as historical comments. New comments
  reference current files or design docs; do not add `# R<number>:` round
  headers.
- When commenting on the removed C++ reference implementation, write
  `cpp-final:<repo-relative path>` (view with `git show cpp-final:<path>`); do
  not write `.cpp`/`.h` paths that do not exist in the current source tree. For
  removed design documents, state that they were removed instead of linking to
  them.

## Modernizing handwritten patterns

Judge by whether a reader can directly see the intent. Two simple comparisons,
explicit length guards, indices with business meaning, and step-by-step
processing can stay. For logic with side effects, resource cleanup, or
evaluation order that needs explanation, keep the clear steps.

Run from the repository root. By default the tool only previews `clear`,
`flag`, `affix`, `member`, and `truth`. Reviewers opt into `loop`, `iterate`,
`choice`, `empty`, and `predicate` as needed. `--rule` may be repeated; when
specified, only the selected rules run. `--all-rules` restores the original full
rule set. `--write` writes only the selected scope; review `--diff` for the same
scope first.

```sh
python3 tools/modernize_compiler.py
python3 tools/modernize_compiler.py --all-rules --diff
python3 tools/modernize_compiler.py --group lower --rule flag --diff
python3 tools/modernize_compiler.py --group lower --rule flag --write
python3 tests/test_modernize_compiler.py
```

- `flag`: only converts function-local variables explicitly annotated `int`
  whose every write is the literal 0/1 and whose reads are used only in
  conditions. Parameters, fields, return values, counters, and values passed to
  other functions are unchanged.
- `loop`: only converts private cursors that start at 0, are bounded by
  `len(list_var)`, and increment by one at the end. Indexed accesses are kept;
  skips cursors used outside the loop, `continue`, explicit sequence mutation,
  or calls to functions other than `len`.
- `iterate`: for `range(len(xs))`, iterate directly when only elements are read,
  and use `enumerate` when indices are also used. Keeps code that may mutate the
  list, capture an existing name, or read the index after the loop.
- `affix`: only handles simple variables annotated `str` and slice comparisons
  against equal-length, non-empty ASCII literals. Skips mismatched lengths,
  stepped slices, and variables that are reassigned.
- `predicate`: only simplifies adjacent branches that return `True` when a
  single comparison holds and `False` otherwise. Keeps reversed branches,
  chained comparisons, and lines with comments.
- `member`: rewrites a trailing loop over a simple-typed list that returns true
  on a match into `in`.
- `choice`: rewrites equality or inequality comparisons of the same string
  variable against multiple literals into `in` or `not in`.
- `clear`: rewrites simple scalar lists cleared item by item with only no-arg
  `pop()` into `clear()`. Keeps batched pops, loops that use the popped value, or
  loops with comments.
- `truth` and `empty`: only simplify comparisons of boolean variables against
  true/false values, and comparisons of string or list length against zero, in
  conditions.
- Rules run in a fixed order until no new changes occur. For example, `loop`
  identifies cursors first, then `iterate` checks whether indices can be
  removed. To rewrite only existing indexed loops, run `--rule iterate --diff`
  alone.
- The tool targets the compiler's statically typed subset and assumes built-in
  names are not globally shadowed and that operations such as indexing do not
  implicitly mutate lists. It is not an equivalence proof for arbitrary Python
  programs. It analyzes per manifest concatenation and does not reformat whole
  files. Keep the working tree clean and review the diff before writing; after
  changes, check shard fingerprints, diffs, and self-hosting; the tool does not
  approve new fingerprints for you.

## Source organization

The following shards are named by responsibility; the manifest, legacy comments,
and split checks continue to use the original logical IDs.

| Physical file | Logical ID | Responsibility |
|---|---|---|
| [container_inference.py](lower/container_inference.py) | `lower_infer2.py` | Use-site inference of container element types |
| [generator_frames.py](lower/generator_frames.py) | `lower_gen2.py` | Generator inference, delegation, and suspend frames |
| [async_calls.py](lower/async_calls.py) | `lower_async2.py` | Coroutine binding, async primitives, and Task/Future calls |

Sources are partitioned as `frontend -> typecheck -> ir / lower -> opt ->
backend -> driver`. This order describes responsibility, **not** concatenation
order. Files keep the original shard text and logical names; adjacent shards may
span a class or function body and cannot be treated as independently importable
Python modules.

Filenames do not repeat the directory's layer prefix, for example
`opt/rotate.py`, `lower/expr.py`, and `driver/cli.py`. Entries such as
`opt_rotate.py` in the manifest and historical comments are stable logical IDs,
not physical paths. Resolve them through `tools/compiler_layout.py`; identical
filenames are allowed in different directories, and global filename searches
must not decide concatenation order. Shared scalar comparison rules live in
`shared/compare.py`; target condition codes belong to `backend/parse.py`. The
optimizer entry point and scheduling are in `opt/registry.py` and `opt/pipe.py`,
not in the IR data model. For boundaries and compatibility rules, see
[architecture.md](../docs/design/architecture.md).

- `python3 tools/selfhost_manifest.py --list`: list logical groups.
- `python3 tools/selfhost_manifest.py --group lower`: show real relative paths.
- `bash tests/check_size.sh`: validate file coverage, shard limits, historical
  declaration order, and signatures.
- `bash bootstrap/bootstrap.sh`: build with the locked seed; afterwards use
  `cmake --build build/native`.

The original C++ version is viewable with `git show cpp-final:src/main.cpp`.

Default bootstrap builds objects per complete function and shared class
interface rather than treating a single L5 file as the only compilation input.
Source order and logical scopes still come from the same manifest. New compiler
helper functions need annotated signatures; declare instance fields explicitly
in the class body or constructor. The serial reference path and fixed points
still validate the full L5; see [bootstrap/README.md](../bootstrap/README.md) for
partitioned self-build.

## Targets

Target descriptions are centralized in the `TargetSpec` table in
[backend/abi.py](backend/abi.py): canonical name and aliases, object format,
default suffix, cross-toolchain environment variables, runtime lookup, link
libraries/stack, runner, and ASan and LLP64 capabilities. Backend `TargetABI`
and the [driver](driver/win.py) read target differences from this table; when
adding another x86-64 platform, add the target description first, then complete
its toolchain and runtime support. See
[targets.md](../docs/reference/targets.md) for the platform matrix.

## Cross-stage constraints

- A program build and a single-file compilation use different contexts; choose
  state ownership with that distinction in mind, and handle dependency restarts
  and cross-stage handoffs explicitly.
- Data that must survive lowering across stages belongs in `IrMod.facts`; class
  layouts, symbols, and function frame facts follow the same ownership and
  generation timing.
- Backend functions share the module's `TargetTypes`. Before changing heap
  objects, tags, or argument rules, distinguish public type shape, slots, fields,
  and generator criteria.
- The entry point and library identity travel with `IrMod`; machine emission
  options belong to `OutputPlan`, and the cursor belongs to `EmitState`. Deferred
  emission and inline increments hand off through those owners.
- Optimization pass temporaries belong to the current scan; module statistics
  live in `IRModule.stats`, and cross-stage inlining results still travel with
  the function.
- Class-family list inference, contiguous multiply-add, and tuple borrowing
  require admission checks and a defined fallback boundary before they are
  extended.
- Float list updates and ordered reductions keep their guards, register
  constraints, and fallback requirements.
- Object traversal, direct integer addressing, and read-only float projections
  have explicit limits and fallback conditions; see
  [container-boundary.md](../docs/reference/container-boundary.md).
- Character condition appends, tuple tests, and runtime library paths have
  documented limits.
- Low-frequency reads in natural loops, single-use integers, and forward
  annotations have explicit boundaries.
- Shared integer projections, loop addresses, and equivalent branches apply only
  within their audited boundaries.
- Aggregate loops share common constraints; object receiver commits and numeric
  order follow them.
- Dynamic string layout and literal compatibility are defined by
  [dynamic-representation.md](../docs/reference/dynamic-representation.md).
- Compact pages and slice holding follow the string slab contract.
- O2 private string lists require a usage proof, have borrow boundaries, and
  degrade under stated conditions.
- Shared text storage, private dictionaries, direct tokenization, and call
  boundaries follow the text storage contract.
- Print evaluation and ownership, read-only text spans, and container layout
  conventions follow the runtime design in
  [runtime.md](../docs/design/runtime.md).
- Dynamic dictionary value storage types and cross-thread release queues follow
  the runtime memory model.
- Cross-block live intervals and reusable integer/float register constraints
  apply to register allocation.
- Float update windows, projection, and target merge constraints are fixed by
  the backend.
- Guarded integer comparison chains and recursive call frames keep their
  constraints.
- Hardware dispatch, vector paths, and original-order accumulation keep their
  constraints.
- Four-way virtual register allocation, integer streams, and fallback paths keep
  their constraints.
- Character batch writes, dictionary key identity hits, and object aggregation
  have explicit publication conditions.
