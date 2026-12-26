# sorted/list.sort key= supports bound methods on type names: str.lower etc.
print(sorted(["b", "A", "c"], key=str.lower))
print(sorted(["  b", "a "], key=str.strip))
print(sorted(["b", "A"], key=str.upper))
print(sorted(["ab", "A"], key=str.capitalize))

xs = ["Bb", "aa"]
xs.sort(key=str.lower, reverse=True)
print(xs)

# Old form regression
print(sorted([3, 1, 2], key=abs))
print(sorted(["bbb", "a"], key=len))
ys = [3, 1, 2]
ys.sort(key=lambda v: -v)
print(ys)

# --- expect ---
# ['A', 'b', 'c']
# ['a ', '  b']
# ['A', 'b']
# ['A', 'ab']
# ['Bb', 'aa']
# [1, 2, 3]
# ['a', 'bbb']
# [3, 2, 1]
