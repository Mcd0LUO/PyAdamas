counter: int = 0
step: int = 3

def bump(n: int) -> int:
    return n + step

counter = bump(counter)
counter = bump(counter)
print(counter)
