# expect: 'g' may not return a value on all paths
# P1-C4: while 1 (constant true) is the same; a break hidden in an if still exits the loop.
def g(x: int) -> int:
    while 1:
        if x > 0:
            break

print(g(1))
