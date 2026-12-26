# iterate another generator inside a generator and yield (for-gen streaming iteration)
def inner(n: int):
    for i in range(n):
        yield i + 1

def outer(n: int):
    for x in inner(n):
        yield x * 10

print(list(inner(3)))
print(list(outer(3)))
