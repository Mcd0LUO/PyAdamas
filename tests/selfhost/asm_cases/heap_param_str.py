def slen(s: str) -> int:
    return len(s)

def greet(s: str) -> str:
    return s + "!"

print(slen("abc"), greet("hi"))
print(greet("x"), len(greet("yz")))
