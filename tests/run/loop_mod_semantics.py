# Loop variable modulo semantics regression (non-negative hint / invalidation / nested shadowing).
#
# 0.278 tried strength-reducing 'i % constant -> rotating remainder slot' and reverted it for negative gain
# (see CHANGELOG 0.278: rotation is a loop-carried dependency while the magic-number chain is independent per round and pipelines;
# the remainder slot also worsened register-pool pressure). This case stays as a modulo semantics regression:
#   1. negative start / variable start (the unsigned magic path must not be misused on negatives);
#   2. multiple constants, c=1, powers of two, large constants;
#   3. reassignment in the body invalidates the non-negative hint (including assigning a non-negative value i=7);
#   4. break/continue；
#   5. nested same-name (inner negative range shadows outer -- 0.277 hint-restore hole regression),
#      nested different names, use outside the loop;
#   6. mod in call arguments/subscripts/conditions, mod of mod, negative/variable divisors;
#   7. generators across yield, while/step2/try bodies;
#   8. INT64_MAX boundary, 100k-round stress.

IMAX = 9223372036854775807

def basic(n: int) -> int:
    s = 0
    for i in range(n):
        s += i % 3 + i % 7 + i % 8 + i % 1 + i % 2 + i % 1000000007
    return s
print("basic", basic(100))

def negstart() -> int:
    s = 0
    for i in range(-10, 10):
        s += i % 3 + i % 7 + i % 8
    return s
print("negstart", negstart())

def varstart(a: int) -> int:
    s = 0
    for i in range(a, a + 20):
        s += i % 3 + i % 7
    return s
print("varstart", varstart(-7), varstart(0), varstart(5))

def reassign() -> int:
    s = 0
    for i in range(10):
        i = -5
        s += i % 3
    for i in range(10):
        i = 7
        s += i % 3
    for i in range(10):
        i += 1
        s += i % 3
    return s
print("reassign", reassign())

def brkcont() -> int:
    s = 0
    for i in range(20):
        if i % 2 == 0:
            continue
        if i > 10:
            break
        s += i % 3
    return s
print("brkcont", brkcont())

def nested() -> int:
    s = 0
    for i in range(3):
        for i in range(-4, 0):
            pass
        s += i % 3
    for i in range(3):
        for i in range(4):
            s += i % 3
        s += i % 3
    for a in range(4):
        for b in range(5):
            s += a % 3 + b % 3
    return s
print("nested", nested())

def after() -> int:
    for i in range(5):
        pass
    return i % 3
print("after", after())

def places() -> int:
    xs = [0, 1, 2, 3, 4]
    s = 0
    for i in range(20):
        s += abs(i % 3)
        s += xs[i % 5]
        if i % 4 == 1:
            s += 1
        s += (i % 5) % 3
        s += i // 3
        s += i % -3
        d = 3
        s += i % d
    return s
print("places", places())

def gen():
    for i in range(30):
        yield i % 7
print("gen", list(gen()))

def notreduced() -> int:
    s = 0
    i = 0
    while i < 10:
        s += i % 3
        i += 1
    for i in range(0, 20, 2):
        s += i % 3
    for i in range(10):
        try:
            s += i % 3
        except ZeroDivisionError:
            pass
    return s
print("notreduced", notreduced())

def imax() -> int:
    s = 0
    for i in range(IMAX - 6, IMAX):
        s += i % 3 + i % 7 + i % 8
    return s
print("imax", imax())

def stress() -> int:
    s = 0
    for i in range(100000):
        s += i % 3 + i % 7
    return s
print("stress", stress())
# --- expect ---
# basic 5736
# negstart 150
# varstart 77 76 79
# reassign 30
# brkcont 4
# nested 46
# after 1
# places 136
# gen [0, 1, 2, 3, 4, 5, 6, 0, 1, 2, 3, 4, 5, 6, 0, 1, 2, 3, 4, 5, 6, 0, 1, 2, 3, 4, 5, 6, 0, 1]
# notreduced 27
# imax 48
# stress 399994
