def child():
    try:
        yield 1
    except GeneratorExit:
        print("child exit")
        return 7

def layer():
    x = yield from child()
    print("unexpected", x)
    yield 2

def root():
    try:
        yield from layer()
    except GeneratorExit:
        print("root exit")
        yield 3

g = root()
print(next(g))
print(g.throw(GeneratorExit()))
g.close()

def echo():
    try:
        n = yield 1
        yield n
    except ValueError:
        return 17
    finally:
        print("inner done")

def relay():
    r = yield from echo()
    yield r

def top():
    try:
        yield from relay()
    finally:
        print("top done")

it = top()
print(next(it))
print(it.send(0))
print(it.throw(ValueError("test")))
it.close()
it.close()

# --- expect ---
# 1
# child exit
# root exit
# 3
# 1
# 0
# inner done
# 17
# top done
