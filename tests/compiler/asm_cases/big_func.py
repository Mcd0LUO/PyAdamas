def fact(n: int) -> big:
    r: big = 1
    i: int = 2
    while i <= n:
        r = r * i
        i = i + 1
    return r

def bump(x: big) -> big:
    return x + 1

def take(x: big) -> big:
    y: big = x
    return y

print(fact(20))
print(bump(7))
print(take(3))
