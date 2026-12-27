# Generational GC: young-generation cycles, promoted old-generation cycles, cycles in generator frames and unknown local slots.

def make_cycle(n: int) -> list:
    a = []
    b = [a, n]
    a.append(b)
    return a

# Young cycle: collected by minor after external references disappear.
i = 0
while i < 4000:
    make_cycle(i)
    i += 1

# Keep the reference across one minor (promotes to old generation), then drop it; collected by major.
keep = []
i = 0
while i < 1000:
    keep.append(make_cycle(i))
    i += 1
i = 0
while i < 20000:
    tmp = ["y" * 32, str(i)]
    i += 1
keep = []

# Create enough allocations to trigger major.
i = 0
total = 0
while i < 60000:
    tmp = ["x" * 32, str(i)]
    total += len(tmp[1])
    i += 1
print(total)

# Generator frame holds a cycle: references in slots must be released correctly when the frame is collected (cleared in the sweep phase).
def gen_cycle() -> int:
    a = []
    b = [a]
    a.append(b)
    yield 1
    yield len(a)

g = gen_cycle()
print(next(g))
print(next(g))

# Cycle in an unknown local slot: conservative roots only affect collection timing, not values.
def unknown_local() -> int:
    x: list = []
    y = [x, 1]
    x.append(y)
    return len(x)

print(unknown_local())

# --- expect ---
# 288890
# 1
# 1
# 1
