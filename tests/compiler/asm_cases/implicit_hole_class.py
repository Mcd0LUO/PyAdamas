class Node:
    name: str
    def __init__(self, nm: str) -> None:
        self.name = nm
        self.kids = []
    def addkid(self, k: Node) -> None:
        self.kids.append(k)

class Tree:
    def __init__(self) -> None:
        self.nodes = []
    def add(self, n: Node) -> None:
        self.nodes.append(n)

a: Node = Node('a')
b: Node = Node('b')
a.addkid(b)
t: Tree = Tree()
t.add(a)
print(len(a.kids))
print(a.kids[0].name)
print(len(t.nodes))
