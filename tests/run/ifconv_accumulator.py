# if-conversion: simple diamond (then block = accumulator +/-1, empty else) collapsed into one block.
#
# Criteria (see src/opt/ifconv.cpp):
#   * then block has only non-throwing, side-effect-free instructions not reading possibly invalid pointers;
#     exactly one store and it is last; accumulator must be the same **local slot**; constant k must be +/-1;
#   * then block's only predecessor is the condition block; condition value is bool (0/1 on machine);
#   * function with exception handler / generator / EH flag is left untouched.
# Non-matching (conditional assignment, has else, nested if, indexed load in then block, global accumulator)
# conservatively keeps original branch -- this test also verifies those shapes still output correctly.


def acc_if(n: int) -> int:
    s = 0
    i = 0
    while i < n:
        if i % 2 == 0:
            s = s + 1
        i = i + 1
    return s


def acc_if_minus(n: int) -> int:
    s = 100
    i = 0
    while i < n:
        if i % 3 == 0:
            s = s - 1
        i = i + 1
    return s


def assign_if(n: int) -> int:
    # Conditional assignment (not accumulate) -> keep branch.
    s = 0
    i = 0
    while i < n:
        if i % 2 == 0:
            s = i
        i = i + 1
    return s


def else_if(n: int) -> int:
    # Has else -> minimal version does nothing (keep branch).
    s = 0
    i = 0
    while i < n:
        if i % 2 == 0:
            s = s + 1
        else:
            s = s + 2
        i = i + 1
    return s


def nested_if(n: int) -> int:
    # Nested if: branch inside then block -> untouched.
    s = 0
    i = 0
    while i < n:
        if i % 2 == 0:
            if i % 4 == 0:
                s = s + 1
        i = i + 1
    return s


def load_expr(n: int) -> int:
    # Indexed load in **condition block** (already unconditionally executed each iter) -> then block pure accumulate, safe to convert.
    v = []
    for k in range(n):
        v.append(k % 5)
    s = 0
    i = 0
    while i < n:
        if v[i] == 0:
            s = s + 1
        i = i + 1
    return s


def load_in_then(n: int) -> int:
    # Accumulate expression in then block has indexed load (IndexLoad may raise IndexError) -> conservatively untouched.
    v = []
    for k in range(n):
        v.append(k % 5)
    s = 0
    i = 0
    while i < n:
        if i % 2 == 0:
            s = s + v[i]
        i = i + 1
    return s


def global_acc(n: int) -> int:
    # Global accumulator: minimal version does not handle (branching would make global read/write unconditional per iter).
    global counter
    counter = 0
    i = 0
    while i < n:
        if i % 2 == 1:
            counter = counter + 1
        i = i + 1
    return counter


counter = 0
print("acc_if", acc_if(100))
print("acc_if_minus", acc_if_minus(100))
print("assign_if", assign_if(100))
print("else_if", else_if(100))
print("nested_if", nested_if(100))
print("load_expr", load_expr(100))
print("load_in_then", load_in_then(100))
print("global_acc", global_acc(100))

# --- expect ---
# acc_if 50
# acc_if_minus 66
# assign_if 98
# else_if 150
# nested_if 25
# load_expr 20
# load_in_then 100
# global_acc 50
