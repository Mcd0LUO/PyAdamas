# pyadamas: vt-isolate

# Use runtime intrinsics so the single-object TSan harness needs no module link.

class Item:
    pass

def worker(ch) -> None:
    total = 0
    for i in range(512):
        obj = Item()
        a = _weakref_new(obj)
        b = _weakref_new(obj)
        if _weakref_count(obj) == 1 and _weakref_get(a) is obj:
            total += 1
        del obj
        if _weakref_get(a) == 0 and _weakref_get(b) == 0:
            total += 1
        text = chr(0x400 + i) + chr(0x10000 + i)
        if ord(text[0]) == 0x400 + i and ord(text[1]) == 0x10000 + i:
            total += 1
        values: list[object] = [float(i) + 0.5, True, None]
        if values[0] == float(i) + 0.5 and values[1] is True and values[2] is None:
            total += 1
    ch.send(total)

def main() -> None:
    ch = make_chan(int, 4)
    a = go worker(ch)
    b = go worker(ch)
    c = go worker(ch)
    d = go worker(ch)
    join(a)
    join(b)
    join(c)
    join(d)
    print(ch.recv(), ch.recv(), ch.recv(), ch.recv())

main()

# --- expect ---
# 2048 2048 2048 2048
