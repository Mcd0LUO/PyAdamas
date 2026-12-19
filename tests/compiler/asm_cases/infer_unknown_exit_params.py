class Ctx:
    def __init__(self, swallow: int) -> None:
        self.swallow = swallow

    def __enter__(self):
        return self

    def __exit__(self, t, m, tb):
        return self.swallow == 1

try:
    with Ctx(0):
        raise ValueError("boom")
except ValueError as e:
    print("caught", e)

with Ctx(1):
    raise KeyError("k")
print("suppressed")

