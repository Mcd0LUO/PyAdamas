#!/usr/bin/env bash
# tests/exc/sem_baseline.sh -- exception semantics regression baseline.
#
# Usage:
#   bash tests/exc/sem_baseline.sh              # run the exception subset
#   bash tests/exc/sem_baseline.sh -v           # also print output diffs
#   PYADAMAS_BIN=/path/to/pyadamas bash tests/exc/sem_baseline.sh
#
# Exit code: 0 = all PASS; 1 = at least one FAIL; 2 = usage/environment error.
#
# The case list below covers the exception-related behavior groups in tests/run:
# try/except/else/finally, raise and exception values, frame unwinding and RC
# cleanup, generators/coroutines/async generators, asyncio, and runtime errors.
# Only this filtered subset runs (serially); temporary artifacts live in a
# mktemp directory and are removed on exit.
set -u

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
PY=${PYADAMAS_BIN:-$ROOT/build/native/pyadamas}
VERBOSE=0

for arg in "$@"; do
    case "$arg" in
        -v|--verbose) VERBOSE=1 ;;
        -h|--help)
            sed -n '2,14p' "${BASH_SOURCE[0]}"
            exit 0
            ;;
        *)
            echo "usage: bash tests/exc/sem_baseline.sh [-v]" >&2
            exit 2
            ;;
    esac
done

if [ ! -x "$PY" ]; then
    echo "ERROR: pyadamas binary missing or not executable: $PY" >&2
    echo "       build build/native or set PYADAMAS_BIN=/path/to/pyadamas" >&2
    exit 2
fi

WORK=$(mktemp -d "${TMPDIR:-/tmp}/pyadamas-exc-baseline.XXXXXX") || exit 2
cleanup() { rm -rf "$WORK"; }
trap cleanup EXIT INT TERM

CASES=(
    # try/except/else/finally flow, raise, exception values and chains
    exception_flow_basics
    with_statement_protocol
    exception_dunder_values
    exception_value_propagation
    exception_hierarchy_chain
    exception_value_roundtrip
    exc_finally_flow
    exc_finally_suspend
    exc_binding_cleanup
    uncaught_traceback_stderr
    # frame unwinding, resource cleanup, handler register hazards
    exception_unwind_inline_rc
    handler_loop_carried_slot
    # generators, coroutines, async generators (suspend, throw, close, finally)
    generator_yield_send_close
    yield_from_delegation
    suspend_in_subexpressions
    generator_except_suspend
    generator_throw_yield_from
    generator_finally_suspend
    finally_return_break_continue
    generator_throw_class
    suspend_expression_positions
    generator_exception_rc
    # asyncio and async syntax
    async_coroutine_basics
    asyncio_task_await
    async_with_for_protocol
    async_comprehensions
    asyncgen_asend_aclose
    asyncgen_await_result
    async_aiter_custom
    nested_suspend_slots
    # runtime error entry points, builtins, optimizer interaction
    asyncio_future_task_runtime
    builtins_common_edges
    match_class_patterns
    sequence_index_edges
    simd_reduce_builtins
    licm_invariant_loops
    json_dumps_loads_options
    regex_error_messages
    genexpr_lazy_stream
    genexpr_range_lazy
    range_lazy_object
    functools_enumerate_zip
    csv_reader_writer
    decorated_slot_dunders
    collections_deque_ops
)

# run_one <name> -> 0=PASS, 1=output diff, 2=compile/run failure
# Actual output goes to $WORK/<name>.out; expected output to $WORK/<name>.exp.
run_one() {
    local name=$1
    local src="$ROOT/tests/run/$name.py"
    local out="$WORK/$name.out"
    local rc=0

    if command -v timeout >/dev/null 2>&1; then
        if ( cd "$WORK" && timeout 120 "$PY" run -O0 "$src" ) >"$out" 2>"$WORK/$name.err"; then
            rc=0
        else
            rc=$?
        fi
    else
        if ( cd "$WORK" && "$PY" run -O0 "$src" ) >"$out" 2>"$WORK/$name.err"; then
            rc=0
        else
            rc=$?
        fi
    fi

    if [ "$rc" -ne 0 ]; then
        return 2
    fi

    # Same convention as tests/run: extract the expectation block from the file.
    sed -n '/^# --- expect ---$/,$p' "$src" | tail -n +2 | sed -E 's/^# ?//' > "$WORK/$name.exp"
    if diff -q "$WORK/$name.exp" "$out" >/dev/null 2>&1; then
        return 0
    fi
    return 1
}

pass=0
fail=0
failed=()

for name in "${CASES[@]}"; do
    src="$ROOT/tests/run/$name.py"
    if [ ! -f "$src" ]; then
        printf 'FAIL %s (missing %s)\n' "$name" "$src"
        failed+=("$name")
        fail=$((fail + 1))
        continue
    fi

    st=0
    run_one "$name" || st=$?
    # Retry once on output diff to tolerate millisecond-timer jitter under load.
    if [ "$st" -eq 1 ]; then
        st=0
        run_one "$name" || st=$?
    fi

    case "$st" in
        0)
            printf 'PASS %s\n' "$name"
            pass=$((pass + 1))
            ;;
        1)
            printf 'FAIL %s (output diff)\n' "$name"
            failed+=("$name")
            fail=$((fail + 1))
            if [ "$VERBOSE" -eq 1 ]; then
                echo "  ---- diff (expected vs actual, first 20 lines) ----"
                diff -u "$WORK/$name.exp" "$WORK/$name.out" | head -n 20 | sed 's/^/  | /'
            fi
            ;;
        *)
            printf 'FAIL %s (run failed)\n' "$name"
            failed+=("$name")
            fail=$((fail + 1))
            if [ "$VERBOSE" -eq 1 ]; then
                echo "  ---- output (tail) ----"
                tail -n 12 "$WORK/$name.err" | sed 's/^/  | /'
            fi
            ;;
    esac
done

total=$((pass + fail))
printf 'SUM PASS %d / %d FAIL %d\n' "$pass" "$total" "$fail"
if [ "$fail" -ne 0 ]; then
    printf 'FAILED:'
    printf ' %s' "${failed[@]}"
    echo
    exit 1
fi
exit 0
