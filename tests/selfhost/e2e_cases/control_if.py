def classify(n: int) -> int:
    if n < 0:
        return -1
    elif n == 0:
        return 0
    elif n < 10:
        return 1
    elif n < 100:
        return 2
    else:
        return 3

def absi(n: int) -> int:
    if n < 0:
        return -n
    else:
        return n

print(classify(-5))
print(classify(0))
print(classify(7))
print(classify(42))
print(classify(1000))
print(absi(-7))
print(absi(9))
