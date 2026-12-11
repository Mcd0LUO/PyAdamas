def fdiv(a: float, b: float) -> float:
    return a // b

def fmod(a: float, b: float) -> float:
    return a % b

def fpow(a: float, b: float) -> float:
    return a ** b

print(fdiv(7.5, 2.0))
print(fdiv(-7.5, 2.0))
print(fmod(7.5, 2.0))
print(fmod(-7.5, 2.0))
print(fmod(7.5, -2.0))
print(fpow(2.0, 10.0))
print(fpow(2.5, 2.0))
