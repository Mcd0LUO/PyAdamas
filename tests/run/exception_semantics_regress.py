# Exception semantics regression (0.430): try/except/else/finally trunk, finally and control flow,
# exception objects/custom exceptions, builtin raise points, and -O2 DCE no longer dropping throwing int(float).

# 1) Multi-branch except / tuple except / else / finally
def f(n: int) -> int:
    try:
        if n == 1:
            raise ValueError("one")
        if n == 2:
            raise KeyError("two")
        return 10
    except ValueError:
        return 1
    except (KeyError, IndexError):
        return 2
    else:
        return 0
    finally:
        print("fin", n)


r0 = f(0)
r1 = f(1)
r2 = f(2)
print("f", r0, r1, r2)
try:
    raise ValueError("bare")
except ValueError as e:
    print("as_e", str(e))

# 2) finally: normal path, exception path, return through finally
def g(n: int) -> int:
    try:
        return 1 // n
    finally:
        print("g_fin", n)


gr = g(2)
print("g", gr)
try:
    g(0)
except ZeroDivisionError:
    print("g_caught")
def p() -> int:
    try:
        raise ValueError("orig")
    finally:
        print("p_fin")


try:
    p()
except ValueError:
    print("p_caught")

# 3) Nested try + outer catch after inner finally
def nested(n: int) -> int:
    try:
        try:
            if n == 0:
                raise ValueError("inner")
            return 1
        finally:
            print("inner_fin", n)
    except ValueError:
        return 2


nr0 = nested(0)
nr1 = nested(1)
print("nested", nr0, nr1)

# 4) Custom exceptions + base-class catching
class MyErr(Exception):
    pass


try:
    raise MyErr("custom")
except Exception:
    print("custom_parent")
try:
    raise MyErr("child")
except MyErr as e:
    print("custom_child", str(e))

# 5) finally inside a loop (the continue path runs too)
for i in range(3):
    try:
        if i == 1:
            continue
        print("loop", i)
    finally:
        print("loop_fin", i)

# 6) Builtin raise points (pin types, not messages)
def trig(k: int) -> str:
    try:
        if k == 0:
            x = 1 // 0
        elif k == 1:
            x = [][0]
        elif k == 2:
            d = {}
            x = d["k"]
        elif k == 3:
            x = int("abc")
        elif k == 4:
            x = int(float("inf"))
        else:
            x = 0
        return "ok"
    except ZeroDivisionError:
        return "ZeroDivisionError"
    except IndexError:
        return "IndexError"
    except KeyError:
        return "KeyError"
    except ValueError:
        return "ValueError"
    except OverflowError:
        return "OverflowError"


print("trig", trig(0), trig(1), trig(2), trig(3), trig(4), trig(5))

# 7) -O2 DCE regression: statement-form (unused result) int(float("inf")) must still throw
caught = 0
try:
    int(float("inf"))
except OverflowError:
    caught = 1
print("dce_overflow", caught)
try:
    int(float("nan"))
except ValueError:
    print("dce_nan_ok")

# --- expect ---
# fin 0
# fin 1
# fin 2
# f 10 1 2
# as_e bare
# g_fin 2
# g 0
# g_fin 0
# g_caught
# p_fin
# p_caught
# inner_fin 0
# inner_fin 1
# nested 2 1
# custom_parent
# custom_child child
# loop 0
# loop_fin 0
# loop_fin 1
# loop 2
# loop_fin 2
# trig ZeroDivisionError IndexError KeyError ValueError OverflowError ok
# dce_overflow 1
# dce_nan_ok
