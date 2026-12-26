# break/continue + if branch + multiple yields in a generator loop body
def gen(n: int):
    for i in range(n):
        if i == 1:
            continue
        if i == 4:
            break
        yield i
        yield i + 100

print(list(gen(8)))
