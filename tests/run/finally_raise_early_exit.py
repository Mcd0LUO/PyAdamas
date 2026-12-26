# raise inside finally on early-exit paths: when raise is in the finally body and the try body
# ends with return / break / continue / an exception, the exception must propagate to the caller's
# except (before the fix it hit this function's own cleanup landing pad and exited uncaught).

# 1) normal completion path (already worked, must not regress)
def f_norm() -> int:
    try:
        x = 1
    finally:
        raise ValueError("fin-normal")


# 2) return path (was uncaught before the fix)
def f_ret() -> int:
    try:
        return 1
    finally:
        raise ValueError("fin-ret")


# 3) break path
def f_break() -> int:
    s = 0
    for i in range(3):
        try:
            if i == 1:
                break
            s = s + 1
        finally:
            raise ValueError("fin-break")
    return s


# 4) continue path
def f_cont() -> int:
    s = 0
    for i in range(3):
        try:
            if i == 1:
                continue
            s = s + 1
        finally:
            raise ValueError("fin-cont")
    return s


# 5) try body raises + finally raises: the new exception replaces the original
def f_orig() -> int:
    try:
        raise KeyError("orig")
    finally:
        raise ValueError("fin-orig")


class MyErr(Exception):
    pass


# 6) custom exception raised in finally
def f_custom() -> int:
    try:
        return 1
    finally:
        raise MyErr("fin-custom")


# 7) nested finally: inner runs first, outer raise overrides
def f_nested() -> int:
    try:
        try:
            return 1
        finally:
            x = 2
    finally:
        raise ValueError("fin-nested")


class CM:
    def __enter__(self) -> "CM":
        return self

    def __exit__(self, t: str, m: str, tb: int) -> bool:
        raise ValueError("exit-raise")


# 8) with __exit__ raises on an early-exit path
def f_with() -> int:
    with CM():
        return 1


def run(label: str, k: int) -> None:
    try:
        if k == 0:
            f_norm()
        elif k == 1:
            f_ret()
        elif k == 2:
            f_break()
        elif k == 3:
            f_cont()
        elif k == 4:
            f_orig()
        elif k == 5:
            f_custom()
        elif k == 6:
            f_nested()
        else:
            f_with()
        print(label, "no-exc")
    except ValueError as e:
        print(label, "ValueError", str(e))
    except MyErr as e:
        print(label, "MyErr", str(e))
    except KeyError as e:
        print(label, "KeyError", str(e))


run("norm", 0)
run("ret", 1)
run("brk", 2)
run("cont", 3)
run("orig", 4)
run("custom", 5)
run("nested", 6)
run("with", 7)

# 9) after the fix, a later raise in the same function is still caught by an outer except (pa_eh_depth not over-decremented)
def deeper(k: int) -> int:
    try:
        if k == 0:
            f_ret()
        elif k == 1:
            raise KeyError("after")
        return 0
    except KeyError:
        return 7


v = deeper(1)
print("deeper_ok", v)
try:
    deeper(0)
except ValueError as e:
    print("deeper_outer", str(e))
# raising another exception after early exit + finally raise still uses normal catching
try:
    f_ret()
except ValueError:
    pass
try:
    raise IndexError("later")
except IndexError:
    print("later_ok")

# --- expect ---
# norm ValueError fin-normal
# ret ValueError fin-ret
# brk ValueError fin-break
# cont ValueError fin-cont
# orig ValueError fin-orig
# custom MyErr fin-custom
# nested ValueError fin-nested
# with ValueError exit-raise
# deeper_ok 7
# deeper_outer fin-ret
# later_ok
