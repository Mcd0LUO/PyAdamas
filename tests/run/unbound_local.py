def pick(flag: bool) -> str:
    if flag:
        label = "ready"
    return label


def scalar(flag: bool) -> int:
    if flag:
        value = 0
    return value


def loop(n: int) -> int:
    for i in range(n):
        last = i
    return last


def alias(flag: bool, items: list[int]) -> None:
    if flag:
        other = items
    other.append(7)


def deleted(x: int, flag: bool) -> int:
    del x
    if flag:
        x = 0
    return x


def caught(flag: bool) -> int:
    try:
        if flag:
            v = 4
        return v
    except UnboundLocalError:
        return -1


print(pick(True), scalar(True), loop(2), deleted(5, True))
try:
    print(pick(False))
except UnboundLocalError:
    print("string")
try:
    print(scalar(False))
except NameError:
    print("scalar")
try:
    print(loop(0))
except UnboundLocalError:
    print("loop")
items = [1]
alias(True, items)
try:
    alias(False, items)
except UnboundLocalError:
    print(items)
try:
    print(deleted(5, False))
except UnboundLocalError:
    print("deleted")
print(caught(True), caught(False))


def shadow(flag: bool) -> int:
    err = 7
    try:
        if flag:
            raise ValueError("x")
    except ValueError as err:
        print("seen")
    return err


print(shadow(False))
try:
    print(shadow(True))
except UnboundLocalError:
    print("shadow")


def after() -> None:
    try:
        raise ValueError("x")
    except ValueError as reason:
        print("caught")
    print(reason)


try:
    after()
except UnboundLocalError:
    print("cleared")


def boxed(flag: bool) -> object:
    if flag:
        obj: object = 0
    return obj


try:
    print(boxed(False))
except UnboundLocalError:
    print("boxed")


class Box:
    def __init__(self, v: int):
        self.v = v

    def use(self, flag: bool) -> int:
        if flag:
            link = self
        return link.v


box = Box(42)
print(box.use(True))
try:
    print(box.use(False))
except UnboundLocalError:
    print("method")


def delayed(xs: list[int], flag: bool) -> None:
    del xs
    if flag:
        xs = [3]
    xs.append(5)


try:
    delayed(items, False)
except UnboundLocalError:
    print(items)
delayed(items, True)
print(items)


def retry(n: int) -> int:
    for i in range(n):
        if i == 0:
            current = 2
        if i == 1:
            del current
        if i == 2:
            current = 9
    return current


def pair(flag: bool) -> int:
    if flag:
        left = 1
    else:
        right = 2
    return left + right


for n in range(4):
    try:
        print(retry(n))
    except UnboundLocalError:
        print("empty")
for flag in [True, False]:
    try:
        print(pair(flag))
    except UnboundLocalError as e:
        print(str(e))


def handler(flag: bool) -> int:
    try:
        if flag:
            ready = 11
        raise ValueError("test")
    except ValueError:
        return ready


def protected(flag: bool) -> None:
    try:
        if flag:
            message = "ok"
        print(message)
    except UnboundLocalError:
        print("protected")


print(handler(True))
try:
    print(handler(False))
except UnboundLocalError:
    print("handler")
protected(True)
protected(False)

# --- expect ---
# ready 0 1 0
# string
# scalar
# loop
# [1, 7]
# deleted
# 4 -1
# 7
# seen
# shadow
# caught
# cleared
# boxed
# 42
# method
# [1, 7]
# [1, 7]
# empty
# 2
# empty
# 9
# cannot access local variable 'right' where it is not associated with a value
# cannot access local variable 'left' where it is not associated with a value
# 11
# handler
# ok
# protected
