# class field list[int] written back with its own slice (self.indents = self.indents[0:n-1])
import sys

class Stack:
    items: list[int]

    def __init__(self) -> None:
        self.items = [0, 0]

    def shrink(self) -> None:
        self.items = self.items[0:len(self.items) - 1]

def main() -> int:
    s: Stack = Stack()
    s.shrink()
    print(len(s.items))
    print(s.items[0])
    return 0

sys.exit(main())