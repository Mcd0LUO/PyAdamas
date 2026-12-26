#!/usr/bin/env bash
# tools/selfhost_stage1_frontend.sh -- stage1 frontend layered acceptance (thin wrapper; implementation in selfhost_splice.py)
#
# What it does (a-d see docs/arch/87-r37-splice.md; L5 see docs/arch/94-r40-stage1-full-prep.md):
#   a) reference compiles the L0..L3 splice (lexer/parser/desugar with deterministic renames); tokens/ast parity over all of tests/run;
# later layers include L4_typecheck and L5_full (the entire self-hosted compiler, 26751 lines);
#   b) pa_compiler canonical attempts each layer and records accept / first error;
#   c) accepted layers are emitted -> cc linked -> full-corpus parity in that layer's driver mode (milestone verdict);
#   d) writes report.md + summary.json (including the gap checklist mapping);
# e) L5 baseline: reference builds L5 -> canonical chain, byte-for-byte against reference `ir -O0`/`asm -O0`;
# later splice checks deterministic dedup of 6 duplicate bindings at compiler split boundaries (L5 dup_tops must be 0);
#      --no-l5 skips it; --l5-check-diff = full L5 contract (check/ir/asm, any failure returns 1);
#      --require-stage1-full requires L5 to be accepted by pa_compiler. Faster daily L5 regression:
#      bash tools/selfhost_l5_baseline.sh --canonical --check-diff (builds only the L5 layer).
#
# Typical usage:
#   bash tools/selfhost_stage1_frontend.sh                    # full corpus; default reference=build/lead/pyadamas
#   bash tools/selfhost_stage1_frontend.sh --corpus-limit 30  # quick self-check
#   bash tools/selfhost_stage1_frontend.sh --hook-self-check  # run with reference asm to verify decision hooks
#   bash tools/selfhost_stage1_frontend.sh --require-stage1   # final gate: return 1 if not reached
#   PYADAMAS_STAGE0=/path/to/pyadamas bash tools/selfhost_stage1_frontend.sh
#
# Notes:
#   * Does not build the compiler; does not modify selfhost/*.py; all outputs go to the work dir (default mktemp).
#   * Exit codes: 0 = harness completed and reference baseline 100%;
#                 1 = baseline diff (or --require-stage1 not reached); 2 = environment/build/splice validation failure.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
exec python3 "$ROOT/tools/selfhost_splice.py" stage1 "$@"
