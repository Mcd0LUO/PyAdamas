# collections.Counter 支持 str / tuple 实参（0.952）。
#
# 原来只接受 list：`Counter('abc')` 报 `expects a list, got 'str'`，
# 而按字符计数是 CPython 里很常见的写法（尤其在文本处理里）。
#
# 修法：类型检查放行 Str（元素类型 str）与 Tuple（元素类型取各成员 join）；
# 降级层把 str 用 `StrToList` 转成字符列表再喂运行期（`pa_coll_counter` 只吃 list）。
import collections

print(sorted(collections.Counter('aab').items()))
print(sorted(collections.Counter([1, 2, 2]).items()))
print(collections.Counter('abc').most_common(1))

# tuple 实参
print(sorted(collections.Counter((7, 7, 8)).items()))

# 空串 / 空列表
print(len(collections.Counter('')))
print(len(collections.Counter([])))

# --- expect ---
# [('a', 2), ('b', 1)]
# [(1, 1), (2, 2)]
# [('a', 1)]
# [(7, 2), (8, 1)]
# 0
# 0
