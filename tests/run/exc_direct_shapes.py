# pyadamas: exc-direct
# Plan A step 2 (raise jumps directly to land_direct) semantic comparison: under the PYADAMAS_EXC_DIRECT
# switch output must be identical and also match CPython. Covers: bare except / except Exception /
# except a concrete class (match and re-raise on mismatch) / finally / nested try / re-raise inside a handler /
# raise ... from / re-raise after a direct-jump catch (pa_eh_depth regression) / recursion.
# The switch is off by default; in CI this case covers the 'switch off' semantics and switch-on runs in dedicated verification.
class MyError(Exception):
    pass

class OtherError(Exception):
    pass

def thrower(x: int) -> int:
    if x % 2 == 0:
        raise MyError("even")
    return x

def thrower_key(x: int) -> int:
    if x % 2 == 1:
        raise KeyError("odd")
    return x

# 1) bare except + raise in the same function
def p1(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            if i % 2 == 0:
                raise MyError("x")
        except:
            c += 1
        i += 1
    return c
print("p1", p1(10))

# 2) bare except + cross-function raise (direct jump after inlining)
def p2(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            c += thrower(i)
        except:
            c += 100
        i += 1
    return c
print("p2", p2(10))

# 3) except Exception + match
def p3(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            c += thrower(i)
        except Exception:
            c += 100
        i += 1
    return c
print("p3", p3(10))

# 4) except a concrete class + match (runtime matching still in the dispatch chain)
def p4(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            c += thrower(i)
        except MyError:
            c += 7
        i += 1
    return c
print("p4", p4(10))

# 5) except a concrete class, no match -> re-raise to an outer bare except
def p5(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            try:
                c += thrower(i)
            except KeyError:
                c += 1000
        except:
            c += 3
        i += 1
    return c
print("p5", p5(10))

# 6) finally (old path): finally must run
def p6(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            if i % 2 == 0:
                raise MyError("x")
        except:
            c += 1
        finally:
            c += 10
        i += 1
    return c
print("p6", p6(10))

# 7) nested try: inner typed match, outer bare
def p7(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            try:
                c += thrower_key(i)
            except KeyError:
                c += 11
        except:
            c += 100
        i += 1
    return c
print("p7", p7(10))

# 8) re-raise inside a handler (old path)
def p8(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            try:
                c += thrower(i)
            except MyError:
                raise OtherError("from handler")
        except OtherError:
            c += 5
        i += 1
    return c
print("p8", p8(10))

# 9) raise ... from (old path)
def p9(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            try:
                raise MyError("cause")
            except MyError:
                raise OtherError("outer") from None
        except OtherError:
            c += 9
        i += 1
    return c
print("p9", p9(6))

# 10) pa_eh_depth regression: after a direct-jump catch, later C runtime exceptions / normal try must still be caught
def p10() -> int:
    c = 0
    try:
        raise MyError("first")
    except:
        c += 1
    try:
        xs = [1, 2, 3]
        c += xs[99]
    except:
        c += 2
    try:
        raise KeyError("later")
    except KeyError:
        c += 4
    return c
print("p10", p10())

# 11) recursion: each level has its own protected region
def p11(n: int) -> int:
    c = 0
    try:
        if n > 0:
            c += p11(n - 1)
        else:
            raise MyError("leaf")
    except:
        c += 1
    return c
print("p11", p11(5))

# 12) try inside a generator (suspendable functions have no zero-cost region, always the old path)
def gen_worker(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            if i % 2 == 0:
                raise MyError("g")
        except:
            c += 1
        i += 1
        yield c
    return c

def p12(n: int) -> int:
    total = 0
    for v in gen_worker(n):
        total += v
    return total
print("p12", p12(5))

# 13) subclass matching: except MyError must catch raise Sub(...)
class Sub(MyError):
    pass

def throw_sub(x: int) -> int:
    if x % 2 == 0:
        raise Sub("sub")
    return x

def p13(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            c += throw_sub(i)
        except MyError:
            c += 1
        i += 1
    return c
print("p13", p13(6))

# 14) except Exception does not catch BaseException subclasses (KeyboardInterrupt): an outer bare except does
def p14(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            try:
                raise KeyboardInterrupt
            except Exception:
                c += 1000
        except:
            c += 1
        i += 1
    return c
print("p14", p14(3))

# 15) typed mismatch -> re-raise to the **caller's** try
def inner_nomatch(x: int) -> int:
    try:
        raise MyError("m")
    except KeyError:
        return 1000
    return x

def p15(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            c += inner_nomatch(i)
        except MyError:
            c += 1
        i += 1
    return c
print("p15", p15(4))

# 16) tuple handler (one handler, multiple types): match
class TupA(Exception):
    pass

class TupB(Exception):
    pass

def throw_tup(x: int) -> int:
    if x % 2 == 0:
        raise TupA("a")
    if x % 3 == 0:
        raise TupB("b")
    return 0

def p16(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            c += throw_tup(i)
        except (TupA, TupB):
            c += 10
        i += 1
    return c
print("p16", p16(6))

# 17) tuple handler: no match -> re-raise to the outer level
def throw_other(x: int) -> int:
    if x % 2 == 0:
        raise OtherError("o")
    return x

def p17(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            try:
                c += throw_other(i)
            except (TupA, TupB):
                c += 1000
        except OtherError:
            c += 1
        i += 1
    return c
print("p17", p17(6))

# 18) value raise (builtin exception): e.args / str(e) / type(e).__name__ byte-identical with the old path
def p18(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            raise ValueError("vx")
        except ValueError as e:
            c += 100
            c += len(e.args)
            c += len(str(e))
            if type(e).__name__ == "ValueError":
                c += 1000
        i += 1
    return c
print("p18", p18(3))

# 19) cross-function value raise (direct jump to prep_value after inlining)
def value_throw(x: int) -> int:
    if x % 2 == 0:
        raise ValueError("vx")
    return x

def p19(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            c += value_throw(i)
        except ValueError as e:
            c += 10
            c += len(e.args)
        i += 1
    return c
print("p19", p19(6))

# 20) rich exception instance cross-function raise (direct jump to prep_instance after inlining)
class Rich(Exception):
    def __init__(self, m: str) -> None:
        self.m = m

    def text(self) -> str:
        return self.m

def rich_throw(x: int) -> int:
    if x % 2 == 0:
        raise Rich("rich")
    return x

def p20(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            c += rich_throw(i)
        except Rich as e:
            c += len(e.text())
        i += 1
    return c
print("p20", p20(6))

# 21) raise ... from None (no cause chain: goes through prep_value, same semantics as the old path)
def p21(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            try:
                raise ValueError("x")
            except ValueError:
                raise KeyError("y") from None
        except KeyError as e:
            c += 1
            if e.__cause__ is None:
                c += 10
        i += 1
    return c
print("p21", p21(3))

# 22) raise ... from e (real cause chain: must take the old path, __cause__ preserved)
def p22(n: int) -> int:
    c = 0
    i = 0
    while i < n:
        try:
            try:
                raise ValueError("src")
            except ValueError as e:
                raise KeyError("wrap") from e
        except KeyError as e2:
            c += 1
            if e2.__cause__ is not None:
                c += 10
        i += 1
    return c
print("p22", p22(3))

# --- expect ---
# p1 5
# p2 525
# p3 525
# p4 60
# p5 40
# p6 105
# p7 75
# p8 50
# p9 54
# p10 7
# p11 1
# p12 9
# p13 12
# p14 3
# p15 4
# p16 40
# p17 12
# p18 3309
# p19 42
# p20 21
# p21 33
# p22 33
