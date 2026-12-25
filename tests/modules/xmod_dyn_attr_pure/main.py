from defs import Base, put, fetch

class Entry:
    def __init__(self) -> None:
        self.a = 3
        self.rate = 2.5
        self.flag = True

e = Entry()
put(e, "b", 13)
print(fetch(e, "b"), fetch(e, "rate") == 2.5, fetch(e, "flag"))

b = Base(4)
put(b, "z", 9)
print(fetch(b, "z"), fetch(b, "x"))

# --- expect ---
# 13 True True
# 9 4
