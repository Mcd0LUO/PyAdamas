xs = [1,2,3]
it = iter(xs)
other = iter(it)
fresh = iter(xs)
print(other is it, it is fresh)
print(next(it),next(other),next(fresh))
print(list(it),list(other))


items = [1,2]
cursor = iter(items)
print(next(cursor),next(cursor))
items.append(3)
print(next(cursor,7))
print(next(cursor,7))
items.append(4)
print(next(cursor,8))


chars = iter("中a文")
print(next(chars),list(chars),next(chars,"end"))


nums = iter(range(3,9,2))
print(next(nums),list(nums),next(nums,77))


floats = iter([1.25,3.5])
print(next(floats,2.5),next(floats),next(floats,2.5))


class Bag:
    def __iter__(self) -> object:
        return iter(["one", "two"])

for item in Bag():
    print(item)

# --- expect ---
# True False
# 1 2 1
# [3] []
# 1 2
# 3
# 7
# 8
# 中 ['a', '文'] end
# 3 [5, 7] 77
# 1.25 3.5 2.5
# one
# two
