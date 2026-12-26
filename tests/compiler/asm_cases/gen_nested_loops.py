# nested for loops + inner yield in generator body (inner/outer counters/bounds in frame slots)
def pairs(n: int):
    for i in range(n):
        for j in range(i):
            yield i * 10 + j

print(list(pairs(4)))
