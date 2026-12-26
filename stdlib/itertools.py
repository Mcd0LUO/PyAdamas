"""itertools extension layer (native module plus Python additions).

The native implementation provides chain / islice / product / permutations /
combinations / combinations_with_replacement / zip_longest / accumulate / repeat
and the other operators that need a loop or a state machine; this file adds the
operators that fit in a few list loops.

starmap(f, pairs) dispatches on arity: an unknown callable cannot be invoked as
f(*pairs[i]), so rows of 0..8 arguments are passed explicitly and longer rows
raise ValueError. tee(it, n) returns n list copies (there are no lazy iterators).
chain.from_iterable cannot be written as itertools.chain.from_iterable(...)
because the compiler models chain as a function rather than a class, so
chain_iterables(lists) provides the equivalent one-level flattening.

Semantic boundary: PyAdamas has no generic iteration protocol, so parameters
cannot be annotated as "any iterable". The operators here take lists and return
lists rather than lazy iterators; the result set matches CPython. Native names
take precedence - only interfaces the native side lacks are added here.
"""


def takewhile(predicate: Any, xs: list) -> list:
    out: list = []
    i: int = 0
    while i < len(xs):
        x = xs[i]
        if not predicate(x):
            break
        out.append(x)
        i += 1
    return out


def dropwhile(predicate: Any, xs: list) -> list:
    out: list = []
    i: int = 0
    while i < len(xs):
        if not predicate(xs[i]):
            break
        i += 1
    while i < len(xs):
        out.append(xs[i])
        i += 1
    return out


def filterfalse(predicate: Any, xs: list) -> list:
    out: list = []
    i: int = 0
    while i < len(xs):
        keep: bool = False
        if predicate is None:
            keep = not bool(xs[i])
        else:
            keep = not bool(predicate(xs[i]))
        if keep:
            out.append(xs[i])
        i += 1
    return out


def groupby(xs: list, key: object = None) -> list:
    out: list = []
    cur_key = None
    cur_items: list = []
    i: int = 0
    while i < len(xs):
        x = xs[i]
        k = x
        if not (key is None):
            k = key(x)
        if i == 0:
            cur_key = k
            cur_items = [x]
        elif k == cur_key:
            cur_items.append(x)
        else:
            out.append((cur_key, cur_items))
            cur_key = k
            cur_items = [x]
        i += 1
    if len(xs) > 0:
        out.append((cur_key, cur_items))
    return out


def pairwise(xs: list) -> list:
    out: list = []
    i: int = 1
    while i < len(xs):
        out.append((xs[i - 1], xs[i]))
        i += 1
    return out


def compress(data: list, selectors: list) -> list:
    out: list = []
    i: int = 0
    n: int = len(data)
    if len(selectors) < n:
        n = len(selectors)
    while i < n:
        if selectors[i]:
            out.append(data[i])
        i += 1
    return out

def starmap(f: Any, pairs: list) -> list:
    """Call f with each row of pairs expanded into positional arguments, and return a list.

    An unknown callable cannot be invoked as f(*row), so arity is dispatched on
    len(row) for 0..8 arguments; longer rows raise ValueError. The result set
    matches CPython itertools.starmap, but evaluation is eager and returns a list
    rather than a lazy iterator.
    """
    out: list = []
    i: int = 0
    while i < len(pairs):
        row = pairs[i]
        n: int = len(row)
        if n == 0:
            out.append(f())
        elif n == 1:
            out.append(f(row[0]))
        elif n == 2:
            out.append(f(row[0], row[1]))
        elif n == 3:
            out.append(f(row[0], row[1], row[2]))
        elif n == 4:
            out.append(f(row[0], row[1], row[2], row[3]))
        elif n == 5:
            out.append(f(row[0], row[1], row[2], row[3], row[4]))
        elif n == 6:
            out.append(f(row[0], row[1], row[2], row[3], row[4], row[5]))
        elif n == 7:
            out.append(f(row[0], row[1], row[2], row[3], row[4], row[5], row[6]))
        elif n == 8:
            out.append(f(row[0], row[1], row[2], row[3], row[4], row[5], row[6], row[7]))
        else:
            raise ValueError("starmap: row has more than 8 items")
        i += 1
    return out


def tee(it: list, n: int = 2) -> list:
    """Return n independent list copies of it as a list of lists.

    CPython's tee returns n lazy iterators sharing one cache; there are no lazy
    iterators here, so each copy is an independent list. This uses more memory
    than CPython but yields the same results when the sequences are consumed.
    """
    out: list = []
    i: int = 0
    while i < n:
        c: list = []
        j: int = 0
        while j < len(it):
            c.append(it[j])
            j += 1
        out.append(c)
        i += 1
    return out


def batched(xs: list, n: int, strict: bool = False) -> list:
    """Split xs into groups of n and return list[tuple].

    CPython 3.12+ batched is a lazy iterator; pa has no generic iteration
    protocol, so evaluation is eager and each group is a tuple. A trailing group
    shorter than n is kept as is, or raises ValueError when strict=True."""
    if n < 1:
        raise ValueError("n must be at least one")
    out: list = []
    i: int = 0
    total: int = len(xs)
    while i < total:
        chunk: list = []
        j: int = 0
        while j < n and i + j < total:
            chunk.append(xs[i + j])
            j += 1
        if strict and len(chunk) < n:
            raise ValueError("batched(): incomplete batch")
        out.append(tuple(chunk))
        i += n
    return out


def chain_iterables(lists: list) -> list:
    """Flatten one level: equivalent to CPython itertools.chain.from_iterable(lists).

    It cannot be named chain.from_iterable because pa models the native chain as a
    function object, and attribute access on it fails to compile ('func' object
    has no method 'from_iterable'); a function cannot carry attributes. Use
    itertools.chain_iterables([[1], [2, 3]]) instead; evaluation is eager and
    returns a list.
    """
    out: list = []
    i: int = 0
    while i < len(lists):
        sub = lists[i]
        j: int = 0
        while j < len(sub):
            out.append(sub[j])
            j += 1
        i += 1
    return out
