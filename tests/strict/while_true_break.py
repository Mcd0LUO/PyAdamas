# expect: 'g' may not return a value on all paths
# P1-C4: while True is an infinite loop; only break / return / raise can exit.
# A direct break in the body can still fall out, so a missing return must still be reported.
def g(x: int) -> int:
    while True:
        break

print(g(0))
