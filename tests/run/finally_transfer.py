# Cleanup is evaluated in its lexical loop, not the loop containing return.

def crossing() -> int:
    for i in range(2):
        try:
            for j in range(2):
                return 5
        finally:
            print("cleanup", i)
            break
    return 9

print(crossing())


def cross_continue() -> int:
    for i in range(2):
        try:
            for j in range(2):
                return 5
        finally:
            print(i)
            continue
    return 9

print(cross_continue())


def nested() -> int:
    try:
        try:
            return 1
        finally:
            print("inside")
            return 2
    finally:
        print("outside")

print(nested())


def loop() -> int:
    for i in range(4):
        try:
            if i == 0:
                return 42
            raise ValueError("oops")
        finally:
            print(i)
            if i < 2:
                continue
            break
    return 10

print(loop())


def both() -> int:
    try:
        try:
            return 12
        finally:
            raise ValueError("final")
    except ValueError as exc:
        print(str(exc))
        return 43

print(both())


def choose(flag: bool) -> str:
    s = "hello" + str(flag)
    try:
        return s
    finally:
        s = "changed"
        if flag:
            return s

print(choose(True), choose(False))


class Token:
    def __init__(self, tag: int):
        self.tag = tag
    def __del__(self):
        print("dropped", self.tag)

def run() -> Token:
    try:
        return Token(1)
    finally:
        return Token(2)

x = run()
print(x.tag)
del x
print("done")

def select() -> None:
    for i in range(2):
        try:
            return Token(i)
        finally:
            break
    print("after break")

select()


class Result:
    def __bool__(self) -> bool:
        print("tested")
        return False

class Check:
    def __enter__(self) -> int:
        return 1
    def __exit__(self, t, v, tb) -> Result:
        return Result()

try:
    with Check():
        raise ValueError("x")
except ValueError:
    print("propagated")


class Empty:
    def __enter__(self) -> int:
        return 1
    def __exit__(self, t, v, tb) -> object:
        return ""

try:
    with Empty():
        raise ValueError("x")
except ValueError:
    print("exit false")

class EmptyBytes:
    def __enter__(self) -> int:
        return 1
    def __exit__(self, t, v, tb) -> bytes:
        return b""

try:
    with EmptyBytes():
        raise ValueError("x")
except ValueError:
    print("bytes false")


class Guard:
    def __init__(self, mode: int):
        self.mode = mode

    def __enter__(self):
        print("enter", self.mode)
        return self

    def __exit__(self, t, v, tb):
        print("exit", self.mode, t is None)
        if self.mode == 2:
            raise TypeError("exit raised")
        return self.mode == 1


def attempt(mode: int) -> int:
    with Guard(0), Guard(mode):
        if mode == 0:
            return 2
        raise ValueError("body")
    return 7

for mode in range(3):
    try:
        print(attempt(mode))
    except TypeError:
        print("caught exit")

# --- expect ---
# cleanup 0
# 9
# 0
# 1
# 9
# inside
# outside
# 2
# 0
# 1
# 2
# 10
# final
# 43
# changed helloFalse
# dropped 1
# 2
# dropped 2
# done
# dropped 0
# after break
# tested
# propagated
# exit false
# bytes false
# enter 0
# enter 0
# exit 0 True
# exit 0 True
# 2
# enter 0
# enter 1
# exit 1 False
# exit 0 True
# 7
# enter 0
# enter 2
# exit 2 False
# exit 0 False
# caught exit
