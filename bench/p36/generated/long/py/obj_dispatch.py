# P36 canonical object dispatch workload.
# N is outer repetitions; each repetition visits the same 100 shapes in order.
# The output hashes every area() result, not only their sum.
N = 2560000
FNV_OFFSET = 2166136261
FNV_PRIME = 16777619
MASK = 4294967295

def fnv_int(h: int, value: int) -> int:
    text = str(value) + "\n"
    for i in range(len(text)):
        h = (h ^ ord(text[i])) * FNV_PRIME & MASK
    return h

def hex16(value: int) -> str:
    text = hex(value)[2:]
    while len(text) < 8:
        text = "0" + text
    return text

class Shape:
    def area(self) -> int:
        return 0

class Rect(Shape):
    def __init__(self, w: int, h: int) -> None:
        self.w = w
        self.h = h
    def area(self) -> int:
        return self.w * self.h

class Square(Rect):
    def __init__(self, s: int) -> None:
        self.w = s
        self.h = s

shapes = []
for i in range(100):
    if i % 3 == 0:
        shapes.append(Shape())
    elif i % 3 == 1:
        shapes.append(Rect(i, i + 1))
    else:
        shapes.append(Square(i))

total = 0
digest = FNV_OFFSET
for _ in range(N):
    for shape in shapes:
        area = shape.area()
        total += area
        digest = fnv_int(digest, area)

print("P36_OBJ")
print("N=" + str(N))
print("total=" + str(total))
print("area_hash=" + hex16(digest))
print("")
