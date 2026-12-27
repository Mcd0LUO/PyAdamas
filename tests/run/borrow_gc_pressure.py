# Read-only borrow slot refinement (0.338) under GC pressure: borrowed elements stay reachable through container roots; after
# allocation churn/cycle garbage triggers GC the borrowed value is still alive; parameter roots are held by the caller frame.

def churn_borrow(xs: list[str], n: int) -> int:
    total = 0
    for i in range(n):
        s = xs[0]
        total += len(s)
        junk = ["junk" + str(i), i]
    return total

def cycle_churn(xs: list[str], n: int) -> int:
    total = 0
    for i in range(n):
        s = xs[0]
        total += len(s)
        a = []
        a.append(a)
    return total

def dict_churn(xs: list[str], n: int) -> int:
    total = 0
    for i in range(n):
        s = xs[i % len(xs)]
        d = {s: i}
        total += len(s) + d[s]
    return total

big = ["root" + str(i) for i in range(50)]
print(churn_borrow(big, 30000))
print(cycle_churn(big, 20000))
print(dict_churn(big, 20000))
print(len(big), big[0], big[49])

# --- expect ---
# 150000
# 100000
# 200106000
# 50 root0 root49
