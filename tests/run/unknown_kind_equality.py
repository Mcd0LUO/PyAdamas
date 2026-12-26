# Equality/containment semantics for unknown-kind elements (list_value_eq / chain_elem_eq kind=3/"x")
#
# Background: elements without inferable static type (mixed list[unknown]) were compared as machine words/pointers at runtime:
#   in ["a" + str(0), 1], `("a" + str(0)) in xs` / `xs.index(...)` / `xs == ys` all failed
#   (equal new str objects not found / not equal). Same idea as dict key_kind=3:
#   at runtime recognize heap str -> compare by content; big -> compare numerically; containers/class instances stay identity (avoiding
#   list == tuple false equality).


def contains(xs, p) -> int:
    if p in xs:
        return 1
    return 0


def eq(a, b) -> bool:
    return a == b


# 1) Mixed list[unknown]: in / index / ==
xs = ["a" + str(0), 1, 2.5]
p = "a" + str(0)
print("mixed_in", contains(xs, p))
print("mixed_notin", contains(xs, "b" + str(9)))
print("mixed_index", xs.index(p))

ys = ["a" + str(0), 1]
zs = ["a" + str(0), 1]
print("mixed_eq", eq(ys, zs))
print("mixed_eq_self", eq(ys, ys))
ws = ["a" + str(0), 2]
print("mixed_neq", eq(ys, ws))

# 2) Known type (list[str]) unaffected: content comparison
strs = []
for i in range(4):
    strs.append("s" + str(i))
print("typed_in", contains(strs, "s" + str(2)))
print("typed_index", strs.index("s" + str(2)))

# 3) big inside unknown elements (numeric comparison)
bigs = [10 ** 20, 1]
print("big_in", contains(bigs, 10 ** 20))

# 4) Cross-type: list == tuple must still be False (static type known, typed comparison path)
lt = ["z" + str(0)]
tp = ("z" + str(0),)
print("list_vs_tuple", lt == tp)

# 5) Negative cases: int elements, 0/negative numbers
nums = [0, -1, 5]
print("int_in", contains(nums, 0), contains(nums, -1), contains(nums, 7))

# 6) Known-type nested containers (list[list[int]]): comparison via typed chain path
n1 = [[1, 2], [3]]
n2 = [[1, 2], [3]]
print("nested_known_eq", n1 == n2, n2 == [[1, 2], [3]])

# --- expect ---
# mixed_in 1
# mixed_notin 0
# mixed_index 0
# mixed_eq True
# mixed_eq_self True
# mixed_neq False
# typed_in 1
# typed_index 2
# big_in 1
# list_vs_tuple False
# int_in 1 1 0
# nested_known_eq True True
