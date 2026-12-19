# ref() 取回的是强引用；即使槽类型为 unknown，del 也要交还它。
import weakref

class Box:
    pass

def local() -> None:
    x = Box()
    r = weakref.ref(x)
    y = r()
    del x
    print(y is r(), weakref.getweakrefcount(y))
    del y
    print(r() is None)

local()
x = Box()
r = weakref.ref(x)
y = r()
del x
print(y is r(), weakref.getweakrefcount(y))
del y
print(r() is None)

# --- expect ---
# True 1
# True
# True 1
# True
