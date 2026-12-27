# The temporary except-as binding is released promptly after exit, without affecting references the user saved explicitly.
class E(Exception):
    def __init__(self, n: int):
        self.n = n

    def __del__(self):
        print("drop", self.n)


def binding() -> None:
    try:
        raise E(7)
    except E as e:
        print(e.n)
    print("after")

    for i in range(2):
        try:
            raise E(i)
        except E as e:
            print("loop", e.n)
            if i == 0:
                continue
            break
    print("loop done")

    try:
        try:
            raise E(8)
        except E as e:
            print("rethrow", e.n)
            raise
    except E as other:
        print("caught", other.n)
    print("caught done")

    try:
        raise E(9)
    except E as e:
        saved = e
    print("saved", saved.n)
    del saved
    print("saved done")


binding()

# The except binding is released during return cleanup; a done slot must take over first.
def sub():
    yield 1
    try:
        raise E(10)
    except E as err:
        return err

def outer():
    x = yield from sub()
    print(x.n)

for n in outer():
    print(n)

# --- expect ---
# 7
# drop 7
# after
# loop 0
# drop 0
# loop 1
# drop 1
# loop done
# rethrow 8
# caught 8
# drop 8
# caught done
# saved 9
# drop 9
# saved done
# 1
# 10
# drop 10
