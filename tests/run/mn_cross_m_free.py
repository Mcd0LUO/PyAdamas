# Cross-M free routing: objects allocated by a vthread on another M, when main M drops them
# are handled by owner M's deferred free queue (no heap chain unlink on wrong M).
# Output independent of M count/schedule; PYADAMAS_HEAP_PER_M=1 exercises cross-M routing.
buf: list = []


def worker(n: int) -> None:
    local: list = []
    for i in range(n):
        local.append(str(i))
    buf.append(local)


hs = []
for w in range(4):
    hs.append(go worker(200))
for h in hs:
    join(h)

print(len(buf))
total = 0
for sub in buf:
    total += len(sub)
print(total)

# drop main M references: containers/strings allocated by worker M, freeing uses owner routing.
buf = []
print(len(buf))

# --- expect ---
# 4
# 800
# 0
