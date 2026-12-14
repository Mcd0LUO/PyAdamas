# 类实例的 len()/in 协议（__len__ / __contains__ 的 vcall）
import weakref


class C:
    pass


a = C()
b = C()
ws = weakref.WeakSet([a, b])
print(len(ws))
print(a in ws)
