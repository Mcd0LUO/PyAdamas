# expect: unsupported: iterable type Box
# zip() used to pass a class instance as a list pointer to the runtime -> SIGSEGV.
# Now whitelisted like enumerate(), giving a clear compile error.
class Box:
    def __init__(self) -> None:
        self.xs: list[int] = [1, 2]

for a, b in zip(Box(), [3, 4]):
    print(a, b)
