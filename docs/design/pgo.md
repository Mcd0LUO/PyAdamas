# Offline PGO

Offline profile-guided optimization is explicit and inspectable. A training
executable records basic-block execution counts into a text profile carrying
version, source digest, optimization level, target, and CFG binding. The final
compilation consumes the profile only as branch probability/layout hints in
`o2_layout.py`; final assembly and executables contain no probes. With
`PYADAMAS_PGO_*` unset, O0/O2/O3 behavior and output are unchanged.

## Scope and safety boundaries

- Entry single-file, `x86_64-sysv`, `-O2`/`-O3` only. O0, Win64, other targets,
  non-entry modules, or `PYADAMAS_LTO=1` explicitly ignore PGO (stderr prints
  `pyadamas: PGO ignored: ...`). PGO and LTO cannot be combined.
- Training probes are emitted by the backend at block entry only during training
  builds: `pushfq` with paired `.cfi_adjust_cfa_offset 8`, then
  `lock incq pa_pgo_counts+offset(%rip)`, `popfq` with
  `.cfi_adjust_cfa_offset -8`. They use no general/float scratch registers, do
  not change flags, and do not change the runtime ABI. Counters live in a
  training helper `.c` linked into the training executable; final builds do not
  link that helper, and tools/tests assert final assembly contains no
  `pa_pgo_counts`.
- Profiles provide layout hints only: target block execution counts estimate the
  relative frequency of the two successors. Both call sites of `lay_branch_probs`
  (`lay_path_probs` and `o2_layout_plan`) use the same loaded profile. Profiles do
  not change the CFG, implicit fall-through hard constraints, EH/generator/debug
  paths; layout still enforces existing hard constraints and final self-checks.
  With PGO active, frequency precedes the IR-order prior in preference sorting so
  hot branches become fallthroughs; without PGO the comparator keeps the original
  order.
- Configuration/profiles are read once in `bind_output_plan_target`; layout
  functions no longer read files. Tools force `PYADAMAS_CODEGEN_JOBS=1`; the
  driver also forces a single worker for explicit PGO training/consumption. Entry
  compilation bypasses the module cache, and non-entry modules ignore PGO
  configuration to avoid cache cross-contamination.
- Errors, missing/empty/truncated/oversized (>4 MiB) profiles, duplicate
  header/block, negative counts, counts above `1<<60`, unknown fields, or
  source/opt/target/CFG/block-key mismatches are safely rejected: `tools/pgo.py`
  fails; direct compiler environment-variable use ignores the profile in layout
  and prints a visible stderr hint. `pgo_parse_uint` checks overflow before
  multiplying by 10.
- Final builds are driven by the tool setting `PYADAMAS_PGO_CONFIRM`; the
  compiler validates CFG and block-key sets before scheduling/other backend
  transforms and writes a consumption confirmation at the end. The tool requires
  `status used`, matching CFG/block keys, and `used_branches>0` (per-branch
  counts; multiple branches in a function all count; preference sorting is
  enabled when `>0`). Missing confirmation, bypassed parallel codegen,
  `ignored`, or `no_hit` make the tool fail explicitly.

## Environment variables

Training (set by the tool or used directly):

- `PYADAMAS_PGO_TRAIN=1`
- `PYADAMAS_PGO_SCHEMA=<schema output path>`
- `PYADAMAS_PGO_SOURCE=<source sha256>`
- `PYADAMAS_PGO_OPT=2|3`

Consumption:

- `PYADAMAS_PGO_PROFILE=<profile path>`
- optional `PYADAMAS_PGO_SOURCE=<sha256>`, `PYADAMAS_PGO_OPT=2|3` (the tool
  always sets and verifies them; direct compiler use must match the profile)
- `PYADAMAS_PGO_CONFIRM=<path>` (set by the tool for final builds; the compiler
  writes a consumption confirmation and the tool verifies it strictly)

## Usage

The persistent hot fixture is `bootstrap/pgo_cases/hot.py`:

```bash
COMPILER=build/native/pyadamas
SRC=bootstrap/pgo_cases/hot.py

# Same program, two argv values train opposite branches
python3 tools/pgo.py train --compiler "$COMPILER" --source "$SRC" --opt 2 \
  --profile /tmp/pgo_hot_true.pgo -- 1
python3 tools/pgo.py train --compiler "$COMPILER" --source "$SRC" --opt 2 \
  --profile /tmp/pgo_hot_false.pgo -- 0

# Final rebuild (no probes; keep asm for inspection)
python3 tools/pgo.py build --compiler "$COMPILER" --source "$SRC" --opt 2 \
  --profile /tmp/pgo_hot_true.pgo --output /tmp/pgo_hot_true --asm /tmp/pgo_hot_true.s
python3 tools/pgo.py build --compiler "$COMPILER" --source "$SRC" --opt 2 \
  --profile /tmp/pgo_hot_false.pgo --output /tmp/pgo_hot_false --asm /tmp/pgo_hot_false.s

# Check output against CPython; hot branch fallthrough differs
python3 "$SRC" 1
/tmp/pgo_hot_true 1
python3 "$SRC" 0
/tmp/pgo_hot_false 0
grep -c pa_pgo_counts /tmp/pgo_hot_true.s /tmp/pgo_hot_false.s   # both 0
```

`bootstrap/pgo_cases/hot.py` uses N=700000, base O2 about 32-36 ms (within the
30-300 ms window); CPython outputs are `301955` (argv=1) and `463922` (argv=0).
Check the `hot_1` section in the final asm: true training makes `bb2` the
fallthrough, false training makes `bb1` the fallthrough.

## Profile format

Training writes a schema (block id -> counter index); the helper writes counts
and the tool merges them into a text profile:

```text
PYADAMAS-PGO 1
source <64-hex source sha256>
opt 2
target x86_64-sysv
cfg <FNV-1a 32-bit CFG digest>
blocks <counted blocks>
block <function index> <basic block index> <execution count>
...
```

`cfg` is captured before the first `analyze_func` transform and stored in the
plan; training schema and final consumption/confirmation share the same
pre-transform digest. It binds function/block counts, per-block instruction
counts, and terminator edges. The source digest binds the input text. Training
counts and final consumption are both generated by the self-hosted compiler; no
hand-written probabilities or interpreter simulation are involved.

## Tests and gates

- `bootstrap/test_pgo.py`: profile parsing/rejection, PGO layout effects at both
  `lay_branch_probs` call sites, CFG mismatch fallback, EH skipping, training
  schema/probe flags+CFI checks, explicit enable/LTO rejection.
- `bootstrap/test_pgo_native.py`: with a candidate binary; real
  `bootstrap/pgo_cases/hot.py` training with two argv values, CPython output,
  probe-free final build, opposite hot-branch fallthrough, stale/empty/truncated/
  oversized/duplicate/unknown/negative/limit/no-hit cases, unsupported targets,
  LTO rejection, and visible ignore hints for direct compiler use with bad
  profiles.
- Gate lanes: `test_pgo`, `test_pgo_native`.
- Quick checks: `python3 bootstrap/test_pgo.py` and
  `python3 bootstrap/test_pgo_native.py build/native/pyadamas`.
