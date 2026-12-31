# randint across the full int64 range matches CPython's 65-bit rejection draw.
import random

random.seed(1)
for _ in range(5):
    print(random.randint(-9223372036854775808, 9223372036854775807))
random.seed(7)
print(random.getrandbits(63), random.getrandbits(8), random.getrandbits(32))
# --- expect ---
# 4865782901354085936
# -7048155917072976836
# -931725450029404348
# -7491968275375482579
# 4928188522590161285
# 8742514861359412280 38 1695753998
