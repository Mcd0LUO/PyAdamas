# float params / float return / mixed params / conversion
def scale(a: float, b: float) -> float:
    return a * b

def affine(x: float, k: int, b: float) -> float:
    return x * k + b

def half(x: int) -> float:
    return x / 2

print(scale(1.5, 2.0))
print(scale(0.5, 0.5))
print(affine(1.5, 4, 0.25))
print(half(7))
print(half(8))
print(int(scale(2.5, 2.0)))
print(float(7))
print(int(3.9))
