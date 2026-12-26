# str params / str return / float recursion
def greet(name: str) -> str:
    return "hi, " + name + "!"

def repeat(s: str, n: int) -> str:
    out: str = ""
    for i in range(n):
        out += s
    return out

def slen(s: str) -> int:
    return len(s)

print(greet("pa"))
print(repeat("ab", 3))
print(slen("hello"))

def halve(x: float, n: int) -> float:
    if n == 0:
        return x
    return halve(x * 0.5, n - 1)

print(halve(8.0, 4))
print(greet(repeat("x", 2)))
print(slen(greet("")))
