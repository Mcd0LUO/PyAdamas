class Leaf:
    def __init__(self, v: int) -> None:
        self.v = v

    def get(self) -> int:
        return self.v

class Tree:
    def __init__(self, v: int) -> None:
        self.leaf = Leaf(v)

    def get(self) -> int:
        return self.leaf.get()

t: Tree = Tree(42)
print(t.get())
t2: Tree = Tree(7)
print(t2.get())
