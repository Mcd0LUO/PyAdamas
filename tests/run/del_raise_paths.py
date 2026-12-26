# Raising in __del__ = **immediate abort** (option C, matching C++ std::terminate).
#
# ## Semantics change
#
# Before: "print one line to stderr and swallow", same as CPython.
# Now: the process aborts (SIGABRT, exit code 134) with a clear diagnostic on stderr.
#
# Why:
#   1. **The old implementation had a UAF** -- destruction could trigger during exception unwinding and the C setjmp fallback touched
#      **the exception object being _Unwind**. Observed -O0/-O1 SIGSEGV, ASan reported
#      heap-use-after-free in pa_exc_matches.
#   2. "Swallowing" silently hid destructor failures. Users cannot control destruction timing (any RC drop,
#      possibly during unwinding), and state is already untrustworthy when it throws; compiled-language consensus is not to continue:
#      C++ uses noexcept + std::terminate, Rust panics during unwinding abort directly,
#      Swift deinit cannot throw syntactically.
#
# ## What this case guards
#
# Normal destruction (no exception) works as usual -- this is the main use of __del__ and must not be restricted
# by adding abort. The raising abort path is verified by a targeted script outside tests/timeout:
#
#     pyadamas run del_raises_aborts.py ; echo $?   # expect 134


class Fine:
    def __init__(self, x: int) -> None:
        self.x = x

    def __del__(self) -> None:
        print('fine del', self.x)


class AlsoFine:
    def __del__(self) -> None:
        print('also fine')


def main() -> None:
    a = Fine(1)
    print('normal body')

    # Destruction triggers another destruction (reentrancy guard: inner is skipped, no abort).
    b = AlsoFine()
    print('reentry body')


main()
print('done')

# --- expect ---
# normal body
# reentry body
# also fine
# fine del 1
# done
