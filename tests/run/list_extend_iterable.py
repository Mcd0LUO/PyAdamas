# list.extend(iterable)：生成器表达式 / tuple / str / bytes / range / dict(键) / set。
# CPython 语义：list.extend 接受任意 iterable（R17 selfhost6）。
# 类型检查早就按 iter_elem 放行，降级层原来只认 list/tuple，build 报
# 「list.extend() expects a list」；现在复用 list() 的物化路径再 extend。
def squares(n: int):
    for i in range(n):
        yield i * i


ints = [0]
ints.extend(i for i in range(3))     # generator expression
ints.extend((3, 4))                  # tuple
ints.extend(range(8, 10))            # range
ints.extend({7: 'x', 8: 'y'})        # dict -> keys
ints.extend({5, 6})                  # set
print(sorted(ints))

ys = []
ys.extend(squares(3))                # 用户生成器函数
ys.extend(x + 1 for x in range(2))   # 再接生成器表达式
print(ys)

chars = []
chars.extend('ab')
print(chars)

nums = []
nums.extend(b'cd')                   # bytes -> 字节值
print(nums)

# --- expect ---
# [0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 8, 9]
# [0, 1, 4, 1, 2]
# ['a', 'b']
# [99, 100]
