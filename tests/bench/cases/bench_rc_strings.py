"""RC benchmark: concatenation, storage and release of short-lived strings."""
total = 0
i = 0
while i < 20000:
    s = "value-" + str(i) + "-suffix"
    t = s + "!"
    total += len(t)
    i += 1
print(total)
