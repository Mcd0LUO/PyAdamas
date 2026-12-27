# P0: when an unannotated parameter first receives None and is later monomorphically back-filled with a concrete type, `p is None`
# must not lower to constant false (None and 0 share a shape; numeric slots cannot hold None).
# Covers: explicit None / keyword None / method parameters / None defaults / Optional annotations /
# container elements / recursive self-calls / indirect calls through function-value aliases, and the reverse
# order 'int then None' (existing degradation paths must not regress).
# Output byte-identical with CPython 3.14; same result -O0..-O3.
# Note: None and 0 sharing a shape in the dynamic channel is a pre-existing representation limit (see the
# comment in src/lower/compare_ops.cpp and the nanbox staging plan); this case is the 'is None constant folding' regression and deliberately does not
# pass int 0 into dynamic parameters (it would be judged None, unrelated to this defect).


def three_way(p):
    if p is None:
        return "none"
    elif p > 0:
        return "pos"
    else:
        return "neg"


def is_not_none(p):
    if p is not None:
        return p * 10
    return -1


class Holder:
    def pick(self, p):
        if p is None:
            return "none"
        return p + 100


def with_default(p=None):
    if p is None:
        return "none"
    return p + 1


def keyword_call(p):
    if p is None:
        return "none"
    return p + 2


def none_then_int(p):
    if p is None:
        return "N"
    return "I"


def annotated(p: int | None):
    if p is None:
        return "none"
    return p + 3


def container(xs: list[int | None]):
    out = []
    for x in xs:
        if x is None:
            out.append("N")
        else:
            out.append(str(x))
    return out


def inferred_container(xs):
    out = []
    for x in xs:
        if x is None:
            out.append("N")
        else:
            out.append(str(x))
    return out


def first_is_none(xs):
    if xs[0] is None:
        return "N"
    return "V"


def count_none(xs):
    n = 0
    for x in xs:
        if x is None:
            n += 1
    return n


def classify(p):
    if p is None:
        return "none"
    elif p > 0:
        return "pos"
    else:
        return "neg"


def rec(n):
    if n is None:
        return 100
    if n <= 1:
        return 1
    return n * rec(n - 1)


def h1(p):
    if p is None:
        return "none"
    return p + 1


def h2(p):
    if p is None:
        return "none"
    return p + 2


# None first, int after (the selfhost12 trigger shape)
print(three_way(None))
print(three_way(7))
print(three_way(-3))
# Reverse order: int first, None after (existing p.inferred degradation path, must not regress)
print(three_way(5))
print(three_way(None))
print(is_not_none(None))
print(is_not_none(4))
print(Holder().pick(None))
print(Holder().pick(8))
print(with_default())
print(with_default(9))
print(keyword_call(p=None))
print(keyword_call(6))
# Shortest trigger: only None first and all subsequent calls int (no later None to rescue it to dynamic)
print(none_then_int(None))
print(none_then_int(7))
print(annotated(None))
print(annotated(11))
print(",".join(container([None, 1, 2])))
print(",".join(inferred_container([None, 3])))
print(",".join(inferred_container([4, 5])))
# Container elements: first monomorphized into list[int] by [1,2], then passed [None] of unknown element type
# (list[unknown]) -- `is None` on the element must not fold to constant false.
print(first_is_none([1, 2]))
print(first_is_none([None]))
print(count_none([1, 2]))
print(count_none([None]))
# Reverse order: container of unknown elements arrives first; the function body keeps dynamic element type
print(first_is_none([None]))
print(first_is_none([3, 4]))
# selfhost12 original: three-way if/elif/else, None arrives first and only int afterwards --
# the baseline folded `p is None` to constant false, so None always took the else.
print(classify(None))
print(classify(7))
print(classify(-3))
# Recursive self-call: when a None-then-int call monomorphizes the parameter to int, is None folds to false the same way
print(rec(None))
print(rec(5))
# Function-value merge (sig_aliases): None in indirect-call arguments must also mirror into candidate signatures
fs = [h1, h2]
print(fs[0](None))
print(fs[0](3))
print(fs[1](None))
print(fs[1](4))

# --- expect ---
# none
# pos
# neg
# pos
# none
# -1
# 40
# none
# 108
# none
# 10
# none
# 8
# N
# I
# none
# 14
# N,1,2
# N,3
# 4,5
# V
# N
# 0
# 1
# N
# V
# none
# pos
# neg
# 100
# 120
# none
# 4
# none
# 6
