# Full int64 randrange() with step > 1 and negative step must not wrap count to 0,
# and float("nan(payload)") must raise ValueError uniformly across libc implementations.
import random

random.seed(12345)
lo = -9223372036854775807 - 1
hi = 9223372036854775807

# With step=2, there are 2^63 candidates; drawing 8 times must vary (not stick at lo).
seen: list[int] = []
i = 0
while i < 8:
    v = random.randrange(lo, hi, 2)
    if v not in seen:
        seen.append(v)
    i += 1
print(len(seen) > 1)

# With step=MAX, exact candidates are [lo, lo + MAX, lo + 2*MAX] = [lo, -1, MAX - 1].
hits: list[int] = []
j = 0
while j < 40:
    w = random.randrange(lo, hi, hi)
    if w not in hits:
        hits.append(w)
    j += 1
print(len(hits) == 3 and (lo in hits) and (-1 in hits) and (hi - 1 in hits))

# Negative step across full int64 span.
nhits: list[int] = []
k = 0
while k < 40:
    nw = random.randrange(hi, lo, -hi)
    if nw not in nhits:
        nhits.append(nw)
    k += 1
print(len(nhits) > 1)

# Reject C11 nan(payload) forms uniformly.
nan_ok = False
try:
    x = float("nan(abc)")
    print("UNEXPECTED", x)
except ValueError:
    nan_ok = True
print(nan_ok)

# --- expect ---
# True
# True
# True
# True
