# Value struct constructor evaluation order (left-to-right positional then keywords)
# and opaque C struct pointer fields (ptr[c.FILE]).
cimport cstdio as c

log: list[int] = []

def step(v: int) -> int:
    log.append(v)
    return v

struct Pair:
    a: int
    b: int

p = Pair(b=step(2), a=step(1))
print(p.a, p.b, log[0], log[1])

struct FileBox:
    fp: ptr[c.FILE]
    tag: int = 7

fb0 = FileBox(fp=None)
print(sizeof(FileBox), int(fb0.fp), fb0.tag)
raw = c.tmpfile()
fb1 = FileBox(fp=raw)
print(int(fb1.fp) != 0, fb1 == fb0, fb1 != fb0)
if raw is not None:
    print(c.fclose(raw))

# --- expect ---
# 1 2 2 1
# 16 0 7
# True False True
# 0
