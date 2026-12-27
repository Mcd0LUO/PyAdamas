# Classic user-class iterator protocol: `__iter__` returns self + `__next__`.
#
# Lowering used to support only '__iter__ returns a builtin container/generator'; returning self was rejected with
# `cannot iterate over ... in the code generator` -- a standard CPython shape like `io.StringIO` was unusable.
# CPython standard shape completely unusable.
#
# Implemented like `async for` in gen_async.cpp but synchronous: each round calls `__next__` inside a handler-protected region;
# StopIteration is normal termination (jumping to orelse/end); other exceptions re-raise as-is.
# Same RC trap as the async version: heap values created in the handler region must not be push_temp'd first (`pa_handler_leave`
# clears the temp stack by h->mark), so ownership must be registered after HandlerLeave.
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


# Note: `list(x)` / comprehensions take a **different** lowering entry (plan B in docs section 2.7);
# this round's protocol covers only `for` and `next()`.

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

# __next__ raising a non-StopIteration propagates as-is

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

# io.StringIO is now the canonical CPython shape (__iter__ returns self)
s = io.StringIO('a\nb\n')
print(iter(s) is s)
for line in s:
    print(line, end='')

# next() directly on a class iterator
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
