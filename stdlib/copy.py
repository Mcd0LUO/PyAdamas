"""Copy helpers for this stdlib subset.

Static typing matters here: isinstance cannot narrow an unknown parameter into a
concrete container type, so copy/deepcopy cannot be written as one function that
handles every container. The module instead exposes explicit per-container entry
points:

    copy_list(xs) / copy_dict(d) / copy_set(s) /
    deepcopy_list(xs) / deepcopy_dict(d) / deepcopy_set(s) / deepcopy_any(x)

plus copy(x) and deepcopy(x), which dispatch on the runtime type (and select
correctly whenever the argument type is known at the call site).

deepcopy handles list / dict / set / tuple (a tuple whose elements are all
immutable is returned as the original object, otherwise a new tuple is built)
and keeps an id-to-new-object memo, so self-references and shared sub-structures
are preserved and cycles do not recurse forever. dict keys and values are both
copied recursively; scalars are returned as-is.

Differences from CPython: no __copy__ / __deepcopy__ protocol (a dynamic runtime
protocol this project does not have) and no recursion into class instance fields.
"""


def copy_list(xs: list) -> list:
    """Shallow copy of a list."""
    return xs[:]


def copy_dict(d: dict) -> dict:
    """Shallow copy of a dict."""
    return d.copy()


def copy_set(s: set) -> set:
    """Shallow copy of a set."""
    return set(s)


def _deepcopy_memo(x: Any, memo: dict, tmemo: dict) -> Any:
    if isinstance(x, list):
        key = id(x)
        if key in memo:
            return memo[key]
        out: list = []
        memo[key] = out
        i: int = 0
        while i < len(x):
            out.append(_deepcopy_memo(x[i], memo, tmemo))
            i += 1
        return out
    if isinstance(x, dict):
        key = id(x)
        if key in memo:
            return memo[key]
        out_d: dict = {}
        memo[key] = out_d
        for k in x:
            nk = _deepcopy_memo(k, memo, tmemo)
            out_d[nk] = _deepcopy_memo(x[k], memo, tmemo)
        return out_d
    if isinstance(x, set):
        key = id(x)
        if key in memo:
            return memo[key]
        out_s: set = set()
        memo[key] = out_s
        for v in x:
            out_s.add(_deepcopy_memo(v, memo, tmemo))
        return out_s
    if isinstance(x, tuple):
        key = id(x)
        if key in tmemo:
            return tmemo[key]
        items: list = []
        changed = False
        for item in x:
            ni = _deepcopy_memo(item, memo, tmemo)
            if ni is not item:
                changed = True
            items.append(ni)
        if not changed:
            return x
        tval: tuple[object, ...] = tuple(items)
        tmemo[key] = tval
        return tval
    return x


def deepcopy_list(xs: list) -> list:
    """Deep copy of a list (recurses into list/dict/set/tuple, with a cycle memo)."""
    memo: dict = {}
    tmemo: dict = {}
    return _deepcopy_memo(xs, memo, tmemo)


def deepcopy_dict(d: dict) -> dict:
    """Deep copy of a dict (both keys and values are copied recursively)."""
    memo: dict = {}
    tmemo: dict = {}
    return _deepcopy_memo(d, memo, tmemo)


def deepcopy_set(s: set) -> set:
    """Deep copy of a set (elements are copied recursively)."""
    memo: dict = {}
    tmemo: dict = {}
    return _deepcopy_memo(s, memo, tmemo)


def deepcopy_any(x: Any) -> Any:
    """Copy recursively by runtime type; scalars and unknown arguments come back as-is."""
    memo: dict = {}
    tmemo: dict = {}
    return _deepcopy_memo(x, memo, tmemo)


def copy(x: Any) -> Any:
    """Shallow copy entry point: dispatch on the runtime type (list / dict / set).

    Matches CPython copy.copy: containers come back as new objects sharing their
    elements, while scalars, immutable values and unknown types are returned as-is.
    """
    if isinstance(x, list):
        return copy_list(x)
    if isinstance(x, dict):
        return copy_dict(x)
    if isinstance(x, set):
        return copy_set(x)
    return x


def deepcopy(x: Any) -> Any:
    """Deep copy entry point: copy recursively by runtime type (list/dict/set/tuple)."""
    return deepcopy_any(x)
