log: list[str] = []

def note(tag: str) -> str:
    log.append(tag)
    return tag

try:
    print(1)
except ValueError:
    print(2)
else:
    print((lambda: 3)())

try:
    print(4)
except ValueError:
    print(5)
else:
    print(sum(i for i in range(5)))

assert True, (lambda: note("unused"))()
print(log)

try:
    assert False, (lambda: note("msg"))()
except AssertionError as e:
    print("caught", e)
print(log)

try:
    assert False, 7
except AssertionError as e:
    print("int", e)
print("done")

# --- expect ---
# 1
# 3
# 4
# 10
# []
# caught msg
# ['msg']
# int 7
# done
