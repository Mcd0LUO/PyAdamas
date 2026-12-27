# Cross-frame EH paths: a callee's setjmp try/with must be caught by the callee itself and not
# stolen by the caller's zero-cost try.
#
# Defect: `exc_longjmp` used the process-level predicate `pa_eh_depth > 0`,
# and pa_eh_depth is **dynamically inherited across functions** (only rt_gen/rt_async/rt_agen/
# rt_vthread explicitly save-clear-restore C frames; generated callees never mask it). So:
# So:
#
#     def callee():
#         try:
#             with g: raise ValueError('boom')   # this frame's try contains a with -> setjmp
#         except ValueError: return 11           # <- skipped
#     def caller():
#         try: return callee()                   # zero-cost -> pa_eh_depth > 0
#         except ValueError: return 99           # <- caught wrongly
#
# Effect: `return 99` instead of 11, the with's __exit__ does not run (silent resource leak),
# and the handler record stays on the chain (a later longjmp jumps into a returned frame -> panic).
#
# Fix (runtime only, no codegen change): record pa_eh_depth when a handler is pushed and compare
# 'the deepest handler's push depth' with 'the current depth' on throw -- equal means this frame
# contributed it (use longjmp), unequal means it was inherited from an outer frame (use _Unwind).
#
# Comparison: python3 tests/run/eh_cross_frame_paths.py matches byte-for-byte.


class Probe:
    def __init__(self) -> None:
        pass

    def __enter__(self) -> Probe:
        print('enter')
        return self

    def __exit__(self, t, v, tb) -> bool:
        print('exit')
        return False


probe = Probe()


def callee() -> int:
    try:
        with probe:
            raise ValueError('boom')
    except ValueError:
        return 11
    return 0


def caller() -> int:
    try:
        return callee()
    except ValueError:
        return 99


def two_with() -> int:
    # Two nested with blocks: both __exit__ must run.
    try:
        with probe:
            with probe:
                raise ValueError('deep')
    except ValueError:
        return 7
    return 0


def main() -> None:
    # Take the result then print: print's argument evaluation order differs from CPython (known difference,
    # see docs/reference/compatibility.md); do not hide side effects in arguments.
    r1 = caller()
    print('caller ->', r1)
    r2 = two_with()
    print('two_with ->', r2)

    # Pure zero-cost paths are unaffected: a try without with still works normally.
    def plain() -> int:
        try:
            raise ValueError('x')
        except ValueError:
            return 5
        return 0

    print('plain ->', plain())


main()

# --- expect ---
# enter
# exit
# caller -> 11
# enter
# enter
# exit
# exit
# two_with -> 7
# plain -> 5
