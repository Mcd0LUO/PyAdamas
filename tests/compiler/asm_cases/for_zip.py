def dot(xs: list[int], ys: list[int]) -> int:
    s: int = 0
    for a, b in zip(xs, ys):
        s = s + a * b
    return s

def zip3(xs: list[int], ys: list[str], zs: list[int]) -> int:
    n: int = 0
    for a, b, c in zip(xs, ys, zs):
        n = n + a + c
    return n

def guard(a: dict[str, int], b: dict[str, int]) -> str:
    try:
        for k, v in zip(a, b):
            a["n" + k] = 1
    except RuntimeError as e:
        return str(e)
    return "ok"

print(dot([1, 2, 3], [4, 5, 6]))
print(zip3([1, 2], ["a", "b"], [10, 20]))
print(guard({"a": 1}, {"x": 2}))
