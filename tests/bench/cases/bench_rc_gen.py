"""Generational GC benchmark: large live heap + many short-lived temp containers + a few cycles."""
keep = []
i = 0
while i < 100000:
    keep.append("live-" + str(i))
    i += 1

total = 0
i = 0
while i < 150000:
    tmp = ["x" * 16, str(i), i * 2]
    total = total + len(tmp)
    if i % 50 == 0:
        a = []
        b = [a, i]
        a.append(b)
    i += 1
print(total)
