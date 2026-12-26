"""RC benchmark: construction, concatenation and release of short-lived lists."""
total = 0
i = 0
while i < 5000:
    xs = [i, i + 1, i + 2]
    xs.append(i + 3)
    total += len(xs)
    i += 1
print(total)
