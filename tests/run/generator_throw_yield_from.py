# Generator throw(): injects an exception at the suspension point; yield from forwards it to the sub-generator,
# and when the sub-generator finishes, yield from returns its return value.
# Note: compute values before printing to avoid ordering differences between print items and generator prints.


def g():
    try:
        v = yield 1
        print("g got", v)
    except ValueError as e:
        print("g caught", e)
    yield 2


it = g()
v = next(it)
print("first", v)
v = it.throw(ValueError("boom"))
print("threw", v)
try:
    next(it)
except StopIteration:
    print("done")


# Uncaught: the exception goes to the caller and the generator ends.
def h():
    yield 10
    print("h never")


i2 = h()
v = next(i2)
print("h first", v)
try:
    i2.throw(KeyError("k"))
except KeyError:
    print("escaped")
try:
    next(i2)
except StopIteration:
    print("h stop")


# Already-exhausted generator: the exception is raised directly to the caller.
def empty():
    if False:
        yield 1


i3 = empty()
try:
    next(i3)
except StopIteration:
    print("empty stop")
try:
    i3.throw(RuntimeError("late"))
except RuntimeError as e:
    print("late", e)


# Never-started generator: the body does not run, the exception is raised at entry.
def never():
    print("never body")
    yield 1


i4 = never()
try:
    i4.throw(TypeError("early"))
except TypeError as e:
    print("early", e)
try:
    next(i4)
except StopIteration:
    print("never stop")


# yield from: the sub-generator catches the exception and keeps yielding.
def sub():
    try:
        x = yield "s1"
        print("sub got", x)
        y = yield "s1b"
        print("sub got", y)
    except ValueError as e:
        print("sub caught", e)
        x = yield "s2"
        print("sub got", x)
    return "sub-return"


def outer():
    r = yield from sub()
    print("outer result", r)
    yield "o1"


o = outer()
v = next(o)
print("o", v)
v = o.send("x")
print("o", v)
v = o.throw(ValueError("v"))
print("o", v)
v = o.send("y")
print("o", v)
try:
    next(o)
except StopIteration:
    print("o stop")


# yield from: the sub-generator does not catch it; the exception is re-raised at the outer suspension point.
def sub2():
    yield 1
    yield 2


def outer2():
    try:
        yield from sub2()
    except KeyError:
        print("outer2 caught")
        yield "recovered"


p = outer2()
v = next(p)
print("p", v)
v = p.throw(KeyError("kk"))
print("p", v)
try:
    next(p)
except StopIteration:
    print("p stop")


# yield from: the sub-generator ends after throw; yield from yields its return value.
def sub3():
    try:
        yield 1
    except ValueError:
        return "recovered-value"


def outer3():
    r = yield from sub3()
    print("outer3 result", r)
    yield 9


q = outer3()
v = next(q)
print("q", v)
v = q.throw(ValueError("x"))
print("q", v)
try:
    next(q)
except StopIteration:
    print("q stop")


# Can still close after throw: finally runs during exception propagation and the generator is marked finished.
def g5():
    try:
        yield 1
        yield 2
    finally:
        print("g5 finally")


i5 = g5()
v = next(i5)
print("g5", v)
try:
    i5.throw(KeyError("z"))
except KeyError:
    print("g5 escaped")
i5.close()
print("g5 closed")

# --- expect ---
# first 1
# g caught boom
# threw 2
# done
# h first 10
# escaped
# h stop
# empty stop
# late late
# early early
# never stop
# o s1
# sub got x
# o s1b
# sub caught v
# o s2
# sub got y
# outer result sub-return
# o o1
# o stop
# p 1
# outer2 caught
# p recovered
# p stop
# q 1
# outer3 result recovered-value
# q 9
# q stop
# g5 1
# g5 finally
# g5 escaped
# g5 closed
