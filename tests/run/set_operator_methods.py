# set 的集合运算方法（0.952）：脱糖到已有的集合运算符。
#
# 缺陷：`s.union(t)` / `intersection` / `difference` / `symmetric_difference` /
# `issubset` / `issuperset` / `isdisjoint` 全部报
# `set method '...' is not supported by the code generator yet`。
#
# 而运行期的 `pa_set_union/intersection/difference/symdiff` **早就有了**
# （`| & - ^` 运算符在用），类型检查层也放行 —— 只是方法形态没接上。
#
# 修法：4 个返回集合的方法直接调对应的 RtFn；3 个谓词用已有的 `SetEq` 表达
# （没有独立的 len 入口，各自只多分配 1–2 个临时 set，谓词调用不在热循环里）：
#   a.issubset(b)   ⟺ (a | b) == b
#   a.issuperset(b) ⟺ (a | b) == a
#   a.isdisjoint(b) ⟺ (a & b) == (a - a)   ← (a - a) 就是空集

a = {1, 2, 3}
b = {3, 4}

print('union      ', sorted(a.union(b)))
print('intersect  ', sorted(a.intersection(b)))
print('difference ', sorted(a.difference(b)))
print('symdiff    ', sorted(a.symmetric_difference(b)))

# 结果元素类型正确（能继续当 set 用）
c = a.union(b)
c.add(9)
print('chained    ', sorted(c))

# 谓词
print('issubset T ', {1, 2}.issubset(a))
print('issubset F ', {1, 9}.issubset(a))
print('issuperset ', a.issuperset({1, 2}))
print('disjoint T ', a.isdisjoint({9, 10}))
print('disjoint F ', a.isdisjoint(b))

# 与运算符形态一致
print('same as op ', sorted(a | b) == sorted(a.union(b)),
      sorted(a & b) == sorted(a.intersection(b)),
      sorted(a - b) == sorted(a.difference(b)))

# 空集边界
e = set()
print('empty      ', sorted(a.union(e)), sorted(a.intersection(e)), e.issubset(a), a.isdisjoint(e))

# --- expect ---
# union       [1, 2, 3, 4]
# intersect   [3]
# difference  [1, 2]
# symdiff     [1, 2, 4]
# chained     [1, 2, 3, 4, 9]
# issubset T  True
# issubset F  False
# issuperset  True
# disjoint T  True
# disjoint F  False
# same as op  True True True
# empty       [1, 2, 3] [] True True
