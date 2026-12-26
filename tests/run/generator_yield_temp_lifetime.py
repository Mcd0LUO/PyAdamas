# In next(g).tag the yielded object is an expression temporary. Current PyAdamas
# keeps it alive conservatively until the whole print statement ends (prints "got yielded" then destructs);
# CPython 3.13 releases it right after attribute read / statement arg evaluation (del before got).
# The difference only affects exact temporary release timing, not visible values or cleanup count; Python
# does not guarantee that release point, pinned to current deterministic RC behavior.
class D:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        print("del", self.tag)


def gen():
    try:
        yield D("yielded")
    finally:
        print("gen-fin")


g = gen()
print("got", next(g).tag)
g = None
print("dropped")

# --- expect ---
# got yielded
# del yielded
# gen-fin
# dropped
