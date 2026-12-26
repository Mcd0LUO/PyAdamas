# Return path analysis: while True: / while 1: are constant-true conditions, control cannot
# "fall out" of the loop; only break / return / raise can leave.
# Inner loop break only leaves the inner loop, cannot count for outer while True:
# (bench/compare/fannkuch.py has this shape, old implementation false-reported missing return).
# Counterexamples in tests/strict/while_true_break*.py.


def first_return(n: int) -> int:
    i = 0
    while True:
        if i >= n:
            return i
        i += 1


def fannkuch_shape(n: int) -> tuple:
    # outer while True containing `while True: ... return/break`: same shape as fannkuch.
    i = 0
    total = 0
    while True:
        i += 1
        j = 0
        while True:
            if i >= n:
                return total, i
            if j == 0:
                break
            j += 1
        total += i


def while_one() -> int:
    while 1:
        return 42


def break_then_return(n: int) -> int:
    # while True with break is not infinite; return after loop is the exit.
    i = 0
    while True:
        i += 1
        if i >= n:
            break
    return i


print(first_return(4))
total, i = fannkuch_shape(5)
print(total, i)
print(while_one())
print(break_then_return(3))
# --- expect ---
# 4
# 10 5
# 42
# 3
