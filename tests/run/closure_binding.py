# A captured local and its aliases share binding state, not a sentinel value.
def outer(flag: bool) -> int:
    if flag:
        x = 0
    def get() -> int:
        return x
    return get()

print(outer(True))
try:
    print(outer(False))
except UnboundLocalError:
    print("wrong scope")
except NameError as e:
    print(str(e))


def own(flag: bool) -> str:
    if flag:
        text = "yes"
    def get() -> str:
        return text
    return text

print(own(True))
try:
    print(own(False))
except UnboundLocalError:
    print("owner")


def clear(x: int) -> None:
    def get() -> int:
        return x
    def drop() -> None:
        nonlocal x
        del x
    print(get())
    drop()
    try:
        print(get())
    except NameError:
        print("gone")
    x = 9
    print(get())

clear(3)


def localdel() -> None:
    x = 4
    def get() -> int:
        return x
    del x
    try:
        print(get())
    except NameError:
        print("gone")
    x = 0
    print(get())

localdel()


def late() -> None:
    def get() -> int:
        return value
    def put(v: int) -> None:
        nonlocal value
        value = v
    try:
        print(get())
    except NameError:
        print("late")
    put(8)
    print(get())
    value = 0
    print(get())

late()


def forward(flag: bool) -> int:
    if flag:
        shared = 42
    def middle() -> int:
        def inner() -> int:
            return shared
        return inner()
    return middle()

print(forward(True))
try:
    print(forward(False))
except NameError:
    print("forward")


def alias(flag: bool, items: list[int]) -> None:
    if flag:
        saved = items
    def add() -> None:
        saved.append(5)
    def drop_list() -> None:
        nonlocal saved
        del saved
    def reset() -> None:
        nonlocal saved
        saved = items
    try:
        add()
    except NameError:
        print("no list")
    reset()
    drop_list()
    try:
        drop_list()
    except NameError:
        print("already deleted")
    reset()
    add()
    print(items)

alias(False, [1])
alias(True, [2])


def fractional(flag: bool) -> float:
    if flag:
        x = 1.25
    def get() -> float:
        return x
    return get()

print(fractional(True))
try:
    print(fractional(False))
except NameError:
    print("no float")


def text(flag: bool) -> None:
    if flag:
        value = ""
    def get() -> str:
        return value
    def put(s: str) -> None:
        nonlocal value
        value = s + "!"
    try:
        print(len(get()))
    except NameError:
        print("no string")
    put("ok")
    keep = get()
    put("other")
    print(keep, get())

text(False)
text(True)


def produce(flag: bool) -> None:
    if flag:
        v = 12
    def gen():
        yield v
    for x in gen():
        print(x)

produce(True)
try:
    produce(False)
except NameError:
    print("generator")


def capture_for(n: int) -> int:
    for item in range(n):
        pass
    def latest() -> int:
        return item
    return latest()

print(capture_for(3))
try:
    print(capture_for(0))
except NameError:
    print("empty loop")


def parameter(x: str) -> None:
    def inner() -> str:
        return x
    print(inner())
    del x
    try:
        print(inner())
    except NameError:
        print("gone")
    x = "restored"
    print(inner())

parameter("initial")


def obj(flag: bool) -> object:
    if flag:
        x: object = None
    def get() -> object:
        return x
    return get()

print(obj(True) is None)
try:
    print(obj(False))
except NameError:
    print("unbound object")


def maker(flag: bool):
    if flag:
        value = "escaped"
    def read() -> str:
        return value
    return read

yes = maker(True)
no = maker(False)
print(yes())
try:
    print(no())
except NameError:
    print("escaped empty")


def handler() -> None:
    err = ValueError("before")
    def msg() -> str:
        return str(err)
    try:
        raise ValueError("during")
    except ValueError as err:
        print(msg())
    try:
        print(msg())
    except NameError:
        print("cleaned")

handler()


def outer_error() -> None:
    try:
        raise ValueError("bad")
    except ValueError as e:
        def get_error() -> str:
            return str(e)
        print(get_error())
    try:
        print(get_error())
    except NameError:
        print("cleared")

outer_error()


def check() -> None:
    x = 3
    def clear() -> None:
        nonlocal x
        del x
    clear()
    try:
        print(x)
    except UnboundLocalError:
        print("missing local")
    x = 4
    print(x)

check()

# --- expect ---
# 0
# cannot access free variable 'x' where it is not associated with a value in enclosing scope
# yes
# owner
# 3
# gone
# 9
# gone
# 0
# late
# 8
# 0
# 42
# forward
# no list
# already deleted
# [1, 5]
# already deleted
# [2, 5, 5]
# 1.25
# no float
# no string
# ok! other!
# 0
# ok! other!
# 12
# generator
# 2
# empty loop
# initial
# gone
# restored
# True
# unbound object
# escaped
# escaped empty
# during
# cleaned
# bad
# cleared
# missing local
# 4
