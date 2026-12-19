import weakref

class Box:
    def __init__(self, n: int):
        self.n = n
    def __del__(self):
        print("drop",self.n)
    def add(self, n: int) -> int:
        return self.n + n

funcs = [Box(7).add]
def clear() -> int:
    funcs.clear()
    print("cleared")
    return 3

print(funcs[0](clear()))



class Item:
    def __init__(self, n: int):
        self.n = n

def release() -> None:
    item = Item(9)
    ref = weakref.ref(item)
    def read() -> int:
        return item.n
    print(read())
    del read
    del item
    print(ref() is None)

release()

# --- expect ---
# cleared
# drop 7
# 10
# 9
# True
