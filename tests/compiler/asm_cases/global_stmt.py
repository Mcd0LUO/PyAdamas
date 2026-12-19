counter: int = 0

def reset_then_sum(n: int) -> int:
    global counter
    counter = 0
    i: int = 0
    while i < n:
        counter = counter + 1
        i = i + 1
    return counter

print(reset_then_sum(5))
print(counter)
