# 用户类的经典迭代器协议（0.952）：`__iter__` 返回 self + `__next__`。
#
# 原来降级层只支持「`__iter__` 返回内建容器/生成器」，返回自身时被
# `cannot iterate over ... in the code generator` 拒绝 —— `io.StringIO` 这类
# CPython 标准形状完全用不了。
#
# 实现照 `gen_async.cpp` 的 `async for` 改同步版：每轮在 handler 保护区里调
# `__next__`，StopIteration 视为正常结束（跳 orelse/end），其它异常原样重抛。
# RC 陷阱同 async 版：handler 区内产生的堆值不能先 push_temp（`pa_handler_leave`
# 会按 h->mark 清临时栈），必须等 HandlerLeave 之后再登记所有权。
import io


class Counter:
    def __init__(self, n: int) -> None:
        self.n: int = n
        self.i: int = 0

    def __iter__(self):
        return self

    def __next__(self) -> int:
        if self.i >= self.n:
            raise StopIteration()
        v: int = self.i
        self.i = self.i + 1
        return v


# 注意：`list(x)` / 推导式走的是**另一套**降级入口（见 docs §2.7 的方案 B），
# 本轮的协议只覆盖 `for` 与 `next()`。

# break / continue / else
for x in Counter(10):
    if x == 2:
        break
    print('break', x)
else:
    print('no-break')

for x in Counter(5):
    if x % 2 == 0:
        continue
    print('odd', x)
else:
    print('else-ran')

# __next__ 抛非 StopIteration 时原样传播

class Bad:
    def __init__(self) -> None:
        self.i: int = 0

    def __iter__(self):
        return self

    def __next__(self) -> int:
        self.i = self.i + 1
        if self.i == 2:
            raise ValueError('boom')
        return self.i


try:
    for x in Bad():
        print('bad', x)
except ValueError as e:
    print('caught:', e)

# io.StringIO 现在是 CPython 的正统形状（__iter__ 返回 self）
s = io.StringIO('a\nb\n')
print(iter(s) is s)
for line in s:
    print(line, end='')

# next() 直接作用于类迭代器
c = Counter(2)
print(next(c), next(c))

# --- expect ---
# break 0
# break 1
# odd 1
# odd 3
# else-ran
# bad 1
# caught: boom
# True
# a
# b
# 0 1
