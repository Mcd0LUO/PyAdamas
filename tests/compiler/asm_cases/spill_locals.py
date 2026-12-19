def mix(a: int, b: int, c: int) -> int:
    p: int = a + 1
    q: int = b + 2
    r: int = c + 3
    s: int = p + q
    t: int = q + r
    u: int = p + r
    v: int = s + t + u
    w: int = v - a - b - c
    x: int = w + p + q + r + s + t + u + v
    return x

print(mix(1, 2, 3))
