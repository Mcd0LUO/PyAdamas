# isinstance static folding (scalar domain) and type object comparison.
def kind(x: int) -> int:
    if isinstance(x, int):
        return 1
    return 0

def main() -> int:
    n: int = 7
    s: str = "ab"
    b: bytes = b"xy"
    f: float = 1.5
    print(isinstance(n, int), isinstance(n, str), isinstance(n, object))
    print(isinstance(s, str), isinstance(s, bytes))
    print(isinstance(b, bytes), isinstance(b, str))
    print(isinstance(f, float), isinstance(f, int))
    print(kind(3), kind(4))
    print(type(n) == int, type(n) == str, type(s) == str)
    print(type(f) == float, type(b) == bytes, type(n) != int)
    return 0

main()
