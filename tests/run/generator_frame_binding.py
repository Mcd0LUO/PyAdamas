# A new resume is not a new invocation. Exercise both bound and empty frames.


def values(flag: bool):
    if flag:
        x = 0
    yield 1
    yield x

for flag in [True, False]:
    try:
        for n in values(flag):
            print(n)
    except UnboundLocalError:
        print("missing")


def strings(flag: bool):
    if flag:
        label = "ready"
    yield "start"
    yield label

for flag in [True, False]:
    try:
        for s in strings(flag):
            print(s)
    except UnboundLocalError:
        print("no label")


def trapped(flag: bool):
    try:
        if flag:
            x = 42
        yield 1
        yield x
    except UnboundLocalError:
        yield -1

for flag in [True, False]:
    for val in trapped(flag):
        print(val)


def discard(x: int, flag: bool):
    yield x
    del x
    yield 2
    if flag:
        x = 0
    yield x

for flag in [True, False]:
    try:
        for item in discard(9, flag):
            print(item)
    except UnboundLocalError:
        print("deleted")


def child():
    yield 5

def delegate(flag: bool):
    if flag:
        x = 7
    yield from child()
    yield x

for flag in [True, False]:
    try:
        for item in delegate(flag):
            print(item)
    except UnboundLocalError:
        print("missing outer")


def sent(flag: bool):
    if flag:
        x = 10
    y = yield 1
    yield x + int(y)

for flag in [True, False]:
    channel = sent(flag)
    print(next(channel))
    try:
        print(channel.send(3))
    except UnboundLocalError:
        print("unbound send")
    channel.close()


def receiver(flag: bool):
    if flag:
        code = 8
    try:
        yield 1
    except ValueError:
        yield code

for flag in [True, False]:
    gen = receiver(flag)
    print(next(gen))
    try:
        print(gen.throw(ValueError("go")))
    except UnboundLocalError:
        print("unbound throw")
    gen.close()


def closing(flag: bool):
    if flag:
        x = "closed"
    try:
        yield 1
    finally:
        print(x)

for flag in [True, False]:
    stream = closing(flag)
    print(next(stream))
    try:
        stream.close()
    except UnboundLocalError:
        print("missing close")


def refs(flag: bool, items: list[int]):
    if flag:
        other = items
    yield 1
    other.append(7)
    yield len(other)

for flag in [True, False]:
    data = [3]
    try:
        for value in refs(flag, data):
            print(value)
    except UnboundLocalError:
        print("alias")
    print(data)


def repeated(flag: bool):
    for i in range(3):
        if i == 1 and flag:
            x = i
        yield i
        try:
            yield x
        except UnboundLocalError:
            yield -1

for flag in [True, False]:
    for step in repeated(flag):
        print(step)


def shadow():
    err = 42
    try:
        raise ValueError("bad")
    except ValueError as err:
        yield 1
    yield err

try:
    for val in shadow():
        print(val)
except UnboundLocalError:
    print("cleared exception")


def exception_cell():
    try:
        raise ValueError("oops")
    except ValueError as ex:
        def get() -> str:
            return str(ex)
        yield get()
    yield get()

try:
    for value in exception_cell():
        print(value)
except NameError:
    print("empty cell")


def progress(flag: bool):
    if flag:
        value = 1
    yield 0
    try:
        yield value
    except UnboundLocalError:
        value = 2
        yield value
    yield value

a = progress(True)
b = progress(False)
print(next(a), next(b))
print(next(b), next(a))
print(next(a), next(b))
a.close()
b.close()

# --- expect ---
# 1
# 0
# 1
# missing
# start
# ready
# start
# no label
# 1
# 42
# 1
# -1
# 9
# 2
# 0
# 9
# 2
# deleted
# 5
# 7
# 5
# missing outer
# 1
# 13
# 1
# unbound send
# 1
# 8
# 1
# unbound throw
# 1
# closed
# 1
# missing close
# 1
# 2
# [3, 7]
# 1
# alias
# [3]
# 0
# -1
# 1
# 1
# 2
# 1
# 0
# -1
# 1
# -1
# 2
# -1
# 1
# cleared exception
# oops
# empty cell
# 0 0
# 2 1
# 1 2
