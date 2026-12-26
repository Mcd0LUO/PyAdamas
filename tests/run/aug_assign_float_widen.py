# Augmented assignment widens the target to float (int += float): typecheck widens
# variable/element/field slots to float, but cached target expr type stays int. Lowering
# reads the old value as int: variable gets garbage double like 9.2e18, container element reads
# bit pattern of 1.0 (4607182418800017408, 4.6e18), and -O2 asm fails (operand type mismatch).

class Box:
    def __init__(self) -> None:
        self.v = 1

    def bump(self) -> float:
        self.v += 0.5
        return self.v

def local() -> float:
    x = 1
    x += 0.5
    return x

def list_elem() -> float:
    xs = [1]
    xs[0] += 0.5
    return xs[0]

def dict_elem() -> float:
    d = {1: 1}
    d[1] += 0.5
    return d[1]

g = 1

def global_elem() -> float:
    global g
    g += 0.5
    return g

print(local())
print(list_elem())
print(dict_elem())
print(global_elem())
print(Box().bump())
x = 1
x -= 0.5
print(x)
xs = [2]
xs[0] *= 1.5
print(xs[0])
# --- expect ---
# 1.5
# 1.5
# 1.5
# 1.5
# 1.5
# 0.5
# 3.0
