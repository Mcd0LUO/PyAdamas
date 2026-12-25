class Node:
    def __init__(self) -> None:
        self.next = None

def churn() -> None:
    for i in range(40000):
        n = Node()
        n.next = n

def consume() -> None:
    it = iter(["one", "two", "three"])
    print(next(it))
    churn()
    print(next(it, "lost"))
    churn()
    print(next(it, "lost"))

consume()

def suspended():
    state = ["held"]
    def read() -> str:
        return state[0]
    try:
        raise ValueError("origin")
    except ValueError as e:
        yield read()
        churn()
        print(str(e), read())
        raise

g = suspended()
print(next(g))
churn()
try:
    print(next(g))
except ValueError as error:
    print("reraised", error)
print(next(g, "end"))

def keep() -> None:
    source = ["before", "second"]
    x = iter(source)
    def pull() -> str:
        return next(x, "bad")
    print(pull())
    source.append("after")
    churn()
    print(pull(), pull(), pull())

keep()

# --- expect ---
# one
# two
# three
# held
# origin held
# reraised origin
# end
# before
# second after bad
