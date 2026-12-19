import math
def r(x: float,n: int) -> None:
    print(round(x,n) == x, math.copysign(1.0,round(x,n)))

r(1e-300,305)
r(-3.0,-1000)
r(1.0e300,100)


print(round(1.25e-20,20)==1e-20)
print(round(1.234567e-150,152)==1.23e-150)
print(round(125000000000000000.0,-16)==120000000000000000.0)


print(round(25000000000000000.0,-16)==20000000000000000.0)
print(round(35000000000000000.0,-16)==40000000000000000.0)


try:
    print(round(1.7976931348623157e308,-307))
except OverflowError:
    print("overflow")


print(round(4000000000000000000,-19))
print(round(-9223372036854775808,-100))

# --- expect ---
# True 1.0
# False -1.0
# True 1.0
# True
# True
# True
# True
# True
# overflow
# 0
# 0
