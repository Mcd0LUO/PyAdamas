# Register allocation: variable promotion, calling convention, stack slot layout
#
# Pins the backend's most error-prone and hardest-to-debug areas:
#   1. callee-saved register save slots must not be overwritten by locals
#   2. beyond 5 locals, extra ones correctly fall back to stack slots
#   3. beyond 6 integer params, extra ones passed on stack
#   4. variables live across basic blocks in loops stay correct

def callee(n: int) -> int:
    # these variables are promoted to callee-saved registers
    a = n
    b = a * 2
    c = b + 1
    d = c * 3
    e = d - 4
    return a + b + c + d + e


def caller() -> int:
    # caller also holds some registers; callee must restore them unchanged
    x = 7
    y = 11
    z = 13
    s = callee(5)
    return x + y + z + s


print("caller", caller())
print("callee", callee(1))


def many(a: int) -> int:
    # 12 locals, only the hottest 5 enter registers
    v1 = a
    v2 = v1 + 1
    v3 = v2 + 1
    v4 = v3 + 1
    v5 = v4 + 1
    v6 = v5 + 1
    v7 = v6 + 1
    i = 0
    total = 0
    while i < a:
        total = total + v1 + v2 + v3 + v4 + v5 + v6 + v7
        i = i + 1
    return total + v3 * 2


print("many", many(9))


def eight(a: int, b: int, c: int, d: int, e: int, f: int, g: int, h: int) -> int:
    # 8 params: first 6 in registers, last 2 read from stack
    return a + b * 2 + c * 3 + d * 4 + e * 5 + f * 6 + g * 7 + h * 8


print("eight", eight(1, 2, 3, 4, 5, 6, 7, 8))


def compare(a: int, b: int) -> int:
    # all six comparisons must lower directly to conditional jumps
    n = 0
    if a < b:
        n += 1
    if a <= b:
        n += 10
    if a > b:
        n += 100
    if a >= b:
        n += 1000
    if a == b:
        n += 10000
    if a != b:
        n += 100000
    return n


print("cmp", compare(3, 5), compare(5, 5), compare(9, 2))


def nested(n: int) -> int:
    # nested loops, both loop vars + accumulator live across blocks
    total = 0
    i = 0
    while i < n:
        j = 0
        while j < n:
            total += i * j
            j += 1
        i += 1
    return total


print("nested", nested(6))


def fib(n: int) -> int:
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)


print("fib", fib(15))

# --- expect ---
# caller 119
# callee 20
# many 778
# eight 204
# cmp 100011 11010 101100
# nested 225
# fib 610
