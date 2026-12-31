# pyadamas: lang-gaps
# Untyped __exit__ parameters receive the real exception class and value.
class Catch:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __enter__(self):
        return self

    def __exit__(self, t, exc, tb) -> bool:
        if t is None:
            print(self.tag, "clean")
            return False
        print(self.tag, t is ValueError, isinstance(exc, ValueError), str(exc))
        return True


with Catch("a"):
    print("body")
with Catch("b"):
    raise ValueError("boom")
print("after")

# --- expect ---
# body
# a clean
# b True True boom
# after
