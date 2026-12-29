import math

print(math.sin(0.5), math.cos(0.5), math.tan(0.5))
print(math.sin(math.pi / 2.0), math.cos(0.0), math.tan(0.0))
print(math.asin(0.5), math.acos(0.5), math.atan(0.5), math.atan2(1.0, 2.0))
print(math.sinh(1.0), math.cosh(1.0), math.tanh(1.0))
print(math.asinh(1.0), math.acosh(2.0), math.atanh(0.5))
print(math.exp(1.0), math.exp2(3.0), math.expm1(0.5))
print(math.log(math.e), math.log2(8.0), math.log10(1000.0), math.log1p(0.5))
print(math.log(8.0, 2.0))
print(math.sqrt(2.0), math.cbrt(27.0), math.hypot(3.0, 4.0))
print(math.erf(0.5), math.erfc(0.5))
print(math.gamma(5.0), math.lgamma(5.0) > 3.0 and math.lgamma(5.0) < 3.2)
print(math.fmod(7.5, 2.0), math.pow(2.0, 10.0), math.pow(9.0, 0.5))
try:
    math.log(0.0)
except ValueError:
    print("log_domain")
try:
    math.log(8.0, 1.0)
except ZeroDivisionError:
    print("log_base_one")
try:
    math.sqrt(-1.0)
except ValueError:
    print("sqrt_domain")
try:
    math.acos(2.0)
except ValueError:
    print("acos_domain")
try:
    math.pow(0.0, -1.0)
except ValueError:
    print("pow_domain")
try:
    math.exp(1000.0)
except OverflowError:
    print("exp_overflow")
try:
    math.gamma(0.0)
except ValueError:
    print("gamma_pole")
try:
    math.fmod(1.0, 0.0)
except ValueError:
    print("fmod_domain")
try:
    print(0.0 ** -1.0)
except ZeroDivisionError:
    print("float_pow_zero")
