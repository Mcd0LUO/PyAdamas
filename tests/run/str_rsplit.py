# str.rsplit: previously codegen reported not supported.
print("a.b.c".rsplit(".", 1))
print("a.b.c".rsplit("."))
print("a.b.c".rsplit(".", 0))
print("abc".rsplit())
print("x,,y".rsplit(","))
print("".rsplit(","))

print("ababa".rsplit("aba", 1))
print("α🙂🙂β🙂".rsplit("🙂", 2))
parts = ("x::" * 4096).rsplit("::", -2)
print(len(parts), parts[0], parts[-2], len(parts[-1]))

# --- expect ---
# ['a.b', 'c']
# ['a', 'b', 'c']
# ['a.b.c']
# ['abc']
# ['x', '', 'y']
# ['']
# ['ab', '']
# ['α🙂', 'β', '']
# 4097 x x 0
