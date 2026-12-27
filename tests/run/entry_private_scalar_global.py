# Entry-module private scalar globals promoted across calls: semantic comparison case
def twice(x: int) -> int:
    return x * 2

# 1) Private global + call: promotable, result must be the full accumulation
acc = 0
for i in range(10):
    acc = acc + twice(i)
print(acc)

# 2) Global read by another function: must not promote (bump must see the latest value in the loop)
g = 0
def peek() -> int:
    return g
for i in range(3):
    g = g + peek() + 1
print(g)

# 3) Method calls do not touch the global: promotable
class C:
    def val(self) -> int:
        return 3
c = C()
sum3 = 0
for i in range(5):
    sum3 = sum3 + c.val()
print(sum3)

# 4) Float private global
facc = 0.0
def quarter() -> float:
    return 0.25
for i in range(4):
    facc = facc + quarter()
print(facc)

# 5) Exit value of the loop variable itself (CPython: last element after a range loop)
r = -1
for r in range(4):
    pass
print(r)

# 6) while + private global + call
w = 0
j = 0
while j < 5:
    w = w + twice(1)
    j = j + 1
print(w, j)

# --- expect ---
# 90
# 7
# 15
# 1.0
# 3
# 10 5
