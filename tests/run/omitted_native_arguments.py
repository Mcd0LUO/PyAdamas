import math
import os
import random
import time

print(math.log(8.0) > 2.0, math.log(8.0, 2.0))
print(math.isclose(1.0, 1.1, rel_tol=0.2), os.path.isdir(s="."))
try:
    print(math.log(8.0, 0.0))
except ValueError:
    print("zero base")
zero = 2.0 - 2.0
try:
    print(math.log(8.0, -zero))
except ValueError:
    print("negative zero base")

# Never print the current clock or platform-local time.
utc = time.gmtime()
local = time.localtime()
epoch = time.gmtime(0.0)
print(epoch[0])
try:
    invalid = time.gmtime(-1e299)
except OverflowError:
    print("utc overflow")
seconds = -1e300
try:
    invalid = time.localtime(seconds)
except OverflowError:
    print("local overflow")

random.seed()
random.seed(-9223372036854775808)
print(random.random())
random.seed(-9223372036854775807 - 1)
print(random.random())
minimum: int = -9223372036854775808
random.seed(a=minimum)
print(random.random())
rng = random.Random()
rng.seed()
rng.seed(-9223372036854775808)
print(rng.random())
rng.seed(a=minimum)
print(rng.random())
other = random.Random(-9223372036854775808)
print(other.random())
implicit_minimum = -9223372036854775808
random.seed(implicit_minimum)
print(random.random())
# --- expect ---
# True 3.0
# True True
# zero base
# negative zero base
# 1970
# utc overflow
# local overflow
# 0.5534639983914199
# 0.5534639983914199
# 0.5534639983914199
# 0.5534639983914199
# 0.5534639983914199
# 0.5534639983914199
# 0.5534639983914199
