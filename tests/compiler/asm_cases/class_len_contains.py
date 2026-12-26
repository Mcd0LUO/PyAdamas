# len()/in protocol on class instances (vcall to __len__ / __contains__)
import weakref


class C:
    pass


a = C()
b = C()
ws = weakref.WeakSet([a, b])
print(len(ws))
print(a in ws)
