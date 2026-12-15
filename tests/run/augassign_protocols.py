class Store:
    def __init__(self):
        self.n = 2
    def __getitem__(self, idx: int) -> int:
        print("get", idx)
        return self.n
    def __setitem__(self, idx: int, v: int) -> None:
        print("set", idx, v)
        self.n = v

def tick() -> int:
    print("tick")
    return 1

store = Store()
store[tick()] += 5
print(store.n)


class Counter:
    def __init__(self, n: int):
        self._n = n
    @property
    def val(self) -> int:
        print("read")
        return self._n
    @val.setter
    def val(self, v: int) -> None:
        print("write")
        self._n = v

def recv(counter: Counter) -> Counter:
    print("recv")
    return counter

counter = Counter(7)
recv(counter).val += 1
print(counter.val)


class Bucket:
    def __init__(self, rows: list[int]):
        self.rows = rows
    @property
    def data(self) -> list[int]:
        print("get")
        return self.rows
    @data.setter
    def data(self, val: list[int]) -> None:
        print("set", val is self.rows)
        self.rows = val

b = Bucket([1])
b.data += [2]
print(b.rows)


class Num:
    def __init__(self, i: int):
        self.i = i
    def __iadd__(self, x: int) -> Num:
        print("add", x)
        return Num(self.i + x)

def index() -> int:
    print("index")
    return 0

numbers = [Num(4)]
numbers[index()] += 3
print(numbers[0].i)


class Box:
    def __init__(self, n: int):
        self.n = n
    def __del__(self):
        print("drop", self.n)

def rhs() -> int:
    print("rhs")
    return 2

Box(4).n += rhs()


class Reverse:
    def __init__(self, n: int):
        self.n = n
    def __radd__(self, x: int) -> int:
        print("reverse")
        return self.n + x

def key() -> int:
    print("key")
    return 0

xs = [2]
xs[key()] += Reverse(3)
print(xs)

# --- expect ---
# tick
# get 1
# set 1 7
# 7
# recv
# read
# write
# read
# 8
# get
# set True
# [1, 2]
# index
# add 3
# 7
# rhs
# drop 6
# key
# reverse
# [5]
