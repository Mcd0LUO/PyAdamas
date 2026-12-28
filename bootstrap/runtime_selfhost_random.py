# CPython oracle for P2-05 Random instance MT19937 kernels.
import random

seeds: list[int] = [0, 1, -1, 42, 123456789, 9223372036854775807]
for s in seeds:
    rng = random.Random(s)
    print(s, repr(rng.random()), repr(rng.random()), repr(rng.random()))
    print(rng.randint(-100, 100))
    print(repr(rng.uniform(-2.5, 7.5)))
    items: list[int] = [10, 20, 30, 40, 50, 60, 70, 80]
    print(rng.choice(items))
    rng.shuffle(items)
    print(items)

# Verify twist rollover past 624 words and re-seed reset.
r = random.Random(2026)
first_val = repr(r.random())
i = 0
while i < 350:
    _ = r.random()
    i += 1
print(repr(r.random()), repr(r.random()))
r.seed(2026)
print(first_val == repr(r.random()))

# Error messages.
try:
    print(r.randint(5, 3))
except ValueError as e:
    print("err", len(str(e)) > 0)
empty: list[int] = []
try:
    print(r.choice(empty))
except IndexError as e:
    print("err", len(str(e)) > 0)
