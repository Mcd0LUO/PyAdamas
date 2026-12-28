# pyadamas: rc-page-hint
# pyadamas: rc-index-selftest
# Live aliases must survive table growth, holes and size-class reuse.
class Entry:
    def __init__(self, key: int) -> None:
        self.key = key


def read(value: object) -> int:
    if isinstance(value, Entry):
        return value.key
    return -1


def exercise() -> None:
    data: list[object] = []
    saved: list[object] = []
    for i in range(24000):
        value = Entry(i)
        data.append(value)
        if i % 64 == 0:
            saved.append(value)
    print(data[128] is saved[2], read(saved[2]))
    for j in range(0, 24000, 2):
        data[j] = None
    print(read(data[128]), read(saved[2]))
    for k in range(0, 24000, 2):
        data[k] = Entry(k + 1)
    print(data[128] is saved[2], read(data[128]), read(saved[2]))
    try:
        raise ValueError("drop aliases")
    except ValueError:
        data.clear()
    total = 0
    for item in saved:
        total += read(item)
    print(len(saved), total, read(65536), read(-1))


exercise()

# --- expect ---
# True 128
# -1 128
# False 129 128
# 375 4488000 -1 -1
