# R52 cover1 canonical：模块类 __iter__ 返回生成器（weakref.WeakSet）——
# for 生成器续接 + list(类生成器) 物化。
import weakref


class C:
    pass


a = C()
b = C()
ws = weakref.WeakSet([a, b])
n = 0
for x in ws:
    n += 1
print(n, len(list(ws)))

