# Entry global container borrow (PYADAMAS_BORROW_OPT): semantic comparison
#
# Shape: module-top-level for loop, container and loop variable are entry-private heap globals.
# With borrow the loop variable no longer holds an element reference (saves per-iter inc/dec), container owns elements.
# Pins 5 cases: output of matched shape, loop var value after loop, append-only root,
# must reject borrow when container is deleted in loop body, must reject borrow when container modified by another function.

class Shape:
    def __init__(self, w: int) -> None:
        self.w = w
    def area(self) -> int:
        return self.w

shapes = []
for i in range(6):
    shapes.append(Shape(i))

# 1) Matched shape: nested loops, inner loop only reads borrowed element
total = 0
for r in range(3):
    for s in shapes:
        total += s.area()
print(total)

# 2) Loop var is still last element after loop (borrow cleared only at function exit for globals)
s2 = None
for s2 in shapes:
    pass
print(s2.area())

# 3) append-only root: appending to container in loop body still allows borrow
more = []
for i in range(3):
    more.append(str(i))
cnt = 0
for x in more:
    more.append(x)
    cnt += 1
    if cnt > 10:
        break
print(cnt)

# 4) pop in loop body: container modified -> must reject borrow (borrow would read freed element)
z = []
for i in range(5):
    z.append(Shape(i))
picked = 0
for y in z:
    z.pop()
    picked += 1
    if len(z) == 0:
        break
print(picked)

# 5) Container written by another function -> privacy broken -> must reject borrow
shapes2 = []
for i in range(4):
    shapes2.append(Shape(i))
def add_one() -> None:
    shapes2.append(Shape(9))
add_one()
total2 = 0
for s3 in shapes2:
    total2 += s3.area()
print(total2)

# --- expect ---
# 45
# 5
# 11
# 3
# 15
