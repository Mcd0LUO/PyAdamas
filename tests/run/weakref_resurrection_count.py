# __del__ resurrection must not clear weakrefs early; they must invalidate at final death.
import weakref

saved = []


class Box:
    def __del__(self) -> None:
        print("del", weakref.getweakrefcount(self))
        saved.append(self)


x = Box()
print(weakref.getweakrefcount(x))
r = weakref.ref(x)
print(weakref.getweakrefcount(x))
del x
print(len(saved), r() is saved[0])
saved.clear()
print(len(saved), r() is None)


# During destruction old refs can be read and new ones created; if not resurrected both invalidate right after.
refs = []


class Finalizer:
    def __del__(self) -> None:
        print(refs[0]() is self)
        refs.append(weakref.ref(self))


obj = Finalizer()
refs.append(weakref.ref(obj))
del obj
print(refs[0]() is None, refs[1]() is None)


# Normal refs share a count, container entries count independently; releasing a ref must leave no side-table node.
class Item:
    pass


item = Item()
a = weakref.ref(item)
b = weakref.ref(item)
print(weakref.getweakrefcount(item))
del a
print(weakref.getweakrefcount(item), b() is item)
ws = weakref.WeakSet()
ws.add(item)
ws.add(item)
print(len(ws), weakref.getweakrefcount(item))
del b
print(weakref.getweakrefcount(item))
ws.clear()
print(weakref.getweakrefcount(item))
values = weakref.WeakValueDictionary()
values[1] = item
values[2] = item
print(weakref.getweakrefcount(item))
values.pop(1)
print(weakref.getweakrefcount(item))
del values
print(weakref.getweakrefcount(item))

# --- expect ---
# 0
# 1
# del 1
# 1 True
# 0 True
# True
# True True
# 1
# 1 True
# 1 2
# 1
# 0
# 2
# 1
# 0
