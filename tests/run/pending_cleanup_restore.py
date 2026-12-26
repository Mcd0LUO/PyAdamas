# Exception context (pending/current) restore: cleanup code (with __exit__, finally)
# that raises and catches locally must not swallow the propagating exception. Cleanup ending normally restores the original exception,
# raising a new exception replaces it, and explicit suppression discards it.
# Before the fix: __exit__ reported "reraise without a pending exception", finally reported
# "pa_eh_rethrow: no pending exception to reraise", both exiting 1.
# Expected output verified by CPython 3.14.4 (the return-in-finally in section 5 emits a
# SyntaxWarning to stderr at CPython compile time, not affecting stdout comparison).

# 1) exit_hook: __exit__ raises and catches TypeError, returns False.
class Hook:
    def __enter__(self):
        return self

    def __exit__(self, t, v, tb):
        try:
            raise TypeError("inner")
        except TypeError:
            pass
        return False


try:
    with Hook():
        raise ValueError("outer")
except ValueError:
    print("exit outer")


# 2) finally_case: exception unwinds through finally, finalbody raises and catches TypeError.
try:
    try:
        raise ValueError("outer")
    finally:
        try:
            raise TypeError("local")
        except TypeError:
            pass
except ValueError:
    print("finally outer")


# 3) New exception raised by cleanup replaces the original: both finally and __exit__ paths.
try:
    try:
        raise ValueError("orig")
    finally:
        raise TypeError("from finally")
except TypeError as e:
    print("fin type", e)
except ValueError as e:
    print("fin value", e)


class Replacer:
    def __enter__(self):
        return self

    def __exit__(self, t, v, tb):
        raise TypeError("from exit")


try:
    with Replacer():
        raise ValueError("orig")
except TypeError as e:
    print("exit type", e)
except ValueError as e:
    print("exit value", e)


# 4) Suppress original exception: __exit__ returns True.
class Swallow:
    def __enter__(self):
        return self

    def __exit__(self, t, v, tb):
        return True


with Swallow():
    raise ValueError("suppressed")
print("after with")


# 5) Suppress original exception: return inside finally on the exception path.
def swallow() -> str:
    try:
        raise ValueError("orig")
    finally:
        return "swallowed"


print(swallow())


# 6) Normal exit: neither try/finally nor with raises (local exceptions in cleanup must also be cleaned up).
try:
    print("body")
finally:
    print("cleanup")
with Hook():
    print("with body")
print("done")

# --- expect ---
# exit outer
# finally outer
# fin type from finally
# exit type from exit
# after with
# swallowed
# body
# cleanup
# with body
# done
