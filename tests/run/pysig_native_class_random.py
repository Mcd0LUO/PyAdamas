# .pysig native class declaration (class Random)
#
# random.Random's method table comes from the `class Random:` declaration in stdlib/sigs/random.pysig
# (constructor __init__ + 6 instance methods, @native overrides pa_random_* symbols).
# Expected values all come from CPython 3.x (MT19937 bit-identical for the same seed).
import random

r = random.Random(42)
print("random42", r.random())
xs = [1, 2, 3, 4, 5]
print("randint", r.randint(1, 10))
print("uniform", r.uniform(1.0, 2.0))
print("choice", r.choice(xs))
r.shuffle(xs)
print("shuffle", xs)
r.seed(7)
print("reseed", r.random())
print("ctor42", random.Random(42).random())

from random import Random
r2 = Random(1)
print("from_import", r2.random())

# Default seed uses the INT64_MIN sentinel (approximates CPython None: reset from time/system entropy)
r.seed()
v = r.random()
print("seed_default", isinstance(v, float))

# Unknown attributes must report class 'Random' has no attribute (the declaration is the only source)
# Boundary shapes for sequence/numeric arguments (same seed as CPython)
r = random.Random(7)
print("choice_str", r.choice("abc") in "abc")
print("choice_tuple", r.choice((10, 20)) in (10, 20))
print("uniform_int", r.uniform(1, 2) >= 1.0)
xs = [3, 1, 2]
r.shuffle(xs)
print("shuffle_int", sorted(xs) == [1, 2, 3])
r.seed(5)
print("seed_int", r.random() == random.Random(5).random())
print("noarg_ok", isinstance(random.Random().random(), float))
# --- expect ---
# random42 0.6394267984578837
# randint 1
# uniform 1.7415504997598328
# choice 2
# shuffle [4, 1, 3, 5, 2]
# reseed 0.32383276483316237
# ctor42 0.6394267984578837
# from_import 0.13436424411240122
# seed_default True
# choice_str True
# choice_tuple True
# uniform_int True
# shuffle_int True
# seed_int True
# noarg_ok True
