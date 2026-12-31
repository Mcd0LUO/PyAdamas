# expect: assignment expression cannot be used in a comprehension iterable expression
g = [x for x in (vals := [1, 2])]
print(g)
