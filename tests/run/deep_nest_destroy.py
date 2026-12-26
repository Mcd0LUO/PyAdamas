# Chain release of deeply nested containers (C recursion depth gate / trashcan)
# Purely iterative construction of a deep chain then one-shot drop: baseline overflowed the stack with SIGSEGV at N~60k (discovery);
# after the fix N=100k still completes normally; exit path (no explicit drop) is covered too.

N = 100000

# (1) list deep chain: explicit drop (generated code dec to zero -> dtor cascade)
node = []
i = 0
while i < N:
    node = [node]
    i += 1
print('list built')
node = None
print('list dropped')

# (2) dict deep chain: value is the next-level dict
node = {}
i = 0
while i < N:
    node = {'k': node}
    i += 1
print('dict built')
node = None
print('dict dropped')

# (3) list/dict alternating chain
node = 0
i = 0
while i < N // 2:
    node = [node]
    node = {'k': node}
    i += 1
print('mix built')
node = None
print('mix dropped')

# (4) instance chain (each node has next; dtor cascade also protected by depth gate)
class Link:
    def __init__(self, v: int) -> None:
        self.v = v
        self.next = None

head = None
i = 0
while i < N:
    n = Link(i)
    n.next = head
    head = n
    i += 1
print('link built')
head = None
print('link dropped')

# (5) Survive until process exit: deep chain on global root released by exit cleanup (same dtor cascade)
alive = []
i = 0
while i < N:
    alive = [alive]
    i += 1
print('exit chain built')
# --- expect ---
# list built
# list dropped
# dict built
# dict dropped
# mix built
# mix dropped
# link built
# link dropped
# exit chain built
