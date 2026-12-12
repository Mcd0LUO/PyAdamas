# 零开销 finally 的早退路径：return 穿 finally、continue 穿 try/finally。
def f(n: int) -> int:
    try:
        if n == 1:
            return 10
        return 20
    finally:
        print("fin", n)

def g() -> int:
    total = 0
    for i in range(3):
        try:
            if i == 1:
                continue
            total += i
        finally:
            print("gfin", i)
    return total

r0 = f(0)
r1 = f(1)
print(r0, r1)
gr = g()
print("g", gr)
