import math
x = float("inf")
print(sum([x, 1.0]) == x, sum([-x, 1.0]) == -x, sum([1e308, 1e308]) == x)
print(math.isnan(sum([x,-x])), math.isnan(sum([float("nan"),1.0])))


try:
    print(math.fsum([float("inf"),float("-inf")]))
except ValueError:
    print("domain")
try:
    print(math.fsum([1e308,1e308]))
except OverflowError:
    print("overflow")


print(math.isnan(math.fsum([1.0,float("nan")])))
print(math.fsum([float("inf"),2.0])==float("inf"))


print(sum([1e16,1.0,-1e16]))
print(sum([1e16,1.0,-1e16],2.0))
print(sum([0.1]*10) == 1.0)

# --- expect ---
# True True True
# True True
# domain
# overflow
# True
# True
# 1.0
# 3.0
# True
