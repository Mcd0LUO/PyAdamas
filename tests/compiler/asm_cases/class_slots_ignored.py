# __slots__ (stage0: dunder class variables are not class attributes; evaluated as module-level
# statements at class definition; no layout semantics = accepted marker, not modeled).
class C:
    __slots__ = ("a", "b")

    def __init__(self) -> None:
        self.a = 1

c: C = C()
print(c.a)
