class Box:
    def __init__(self, v: int) -> None:
        self.v = v

    def __del__(self) -> None:
        print("del", self.v)


def main() -> None:
    b: Box = Box(1)
    print("before")
    del b
    print("after")
    c: Box = Box(2)
    c = Box(3)
    print("end")
    del c


main()
