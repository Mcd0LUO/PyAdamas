# expect: unsupported: print(Point)
struct Point:
    x: float
    y: float

print(Point(1.0, 2.0))
