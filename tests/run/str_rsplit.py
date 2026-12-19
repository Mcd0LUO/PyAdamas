# str.rsplit（0.953）：此前 codegen 报 not supported。
print("a.b.c".rsplit(".", 1))
print("a.b.c".rsplit("."))
print("a.b.c".rsplit(".", 0))
print("abc".rsplit())
print("x,,y".rsplit(","))
print("".rsplit(","))

# --- expect ---
# ['a.b', 'c']
# ['a', 'b', 'c']
# ['a.b.c']
# ['abc']
# ['x', '', 'y']
# ['']
