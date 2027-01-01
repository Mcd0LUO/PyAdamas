# enumerate() evaluates iterable before start (CPython order), including keyword
# start and for-loop fallback; enumerate/sum accept empty **{} unpacking.
def src() -> list[str]:
    print("iterable")
    return ["a", "b"]


def st() -> int:
    print("start")
    return 10


print(list(enumerate(src(), start=st())))
print(list(enumerate(src(), st())))
for idx, val in enumerate(src(), start=st()):
    print(idx, val)

print(list(enumerate(["x"], **{})))
print(sum([1, 2, 3], **{}))

# --- expect ---
# iterable
# start
# [(10, 'a'), (11, 'b')]
# iterable
# start
# [(10, 'a'), (11, 'b')]
# iterable
# start
# 10 a
# 11 b
# [(0, 'x')]
# 6
