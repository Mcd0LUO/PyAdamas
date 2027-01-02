# expect: unsupported: declared type mismatch at field Point.x: str -> int (str/bytes assigned to numeric type)
class Point:
    x: int

p = Point()
p.x = "s"
