"""pprint benchmark: pformat nested dict/list (key sort + line wrapping)."""
import pprint

data = {}
i = 0
while i < 40:
    data["key" + str(i)] = [i, i * 2, {"n": i, "s": "v" + str(i), "f": i * 1.5}]
    i += 1

total = 0
k = 0
while k < 600:
    total += len(pprint.pformat(data))
    k += 1
print(total)
