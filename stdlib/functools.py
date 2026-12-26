"""functools extension layer (native module plus Python additions).

The native functools implementation provides reduce / wraps / partial /
lru_cache; this file only adds the CPython interfaces the native side lacks. On
import the compiler compiles the extension source into the module and merges the
interfaces, native names first: names here that the native side does not define
are exported as extension globals. Adding functools API only requires editing
this file, not src/.

Semantic boundaries (PyAdamas does not model runtime function metadata or caches):
- WRAPPER_ASSIGNMENTS / WRAPPER_UPDATES match CPython **3.14**. Earlier versions
  of this module had five entries (including `__annotations__` and missing
  `__type_params__`), while 3.14 has six: PEP 649 replaced `__annotations__` with
  `__annotate__` and PEP 695 added `__type_params__`.
- update_wrapper returns wrapper itself; PyAdamas cannot see a function's
  __name__/__doc__ (the same "skip the whole decorator layer" rule as native
  wraps), which is equivalent here.
- cache is an identity decorator: return values match CPython but results are not
  cached. Use native lru_cache(maxsize=None) for real caching - the extension
  layer cannot obtain the native lru_cache value, and a wrapper cannot forward
  keyword arguments to an unknown function, so a half-working cache is avoided.
- cmp_to_key returns a key function usable as sorted(key=...).

  CPython returns a comparable K instance whose __lt__ calls cmp(a,b). PyAdamas
  sorted dispatches class instance keys through the __lt__ slot (by runtime key
  family), so this returns _Key instances too: each cmp_to_key call appends cmp
  to the module-level _cmp_fns table and takes an id, and a _Key stores (val, fid)
  and looks cmp up when compared. Therefore:
  1. several cmp_to_key keys can coexist and interleave (each with its own fid);
  2. each sorted costs O(N log N) cmp calls, with an O(N) key phase;
  3. _Key is a plain class instance, so comparing `key(a) < key(b)` directly also
     follows cmp (supporting < <= > >= == !=).
  Boundary: key values are _Key instances rather than CPython's K, and comparing
  keys with different fids uses the left operand's cmp (CPython's K does the same).
"""

from typing import Callable

# CPython 3.14 value:
#   ('__module__', '__name__', '__qualname__', '__doc__', '__annotate__', '__type_params__')
WRAPPER_ASSIGNMENTS = ("__module__", "__name__", "__qualname__", "__doc__",
                       "__annotate__", "__type_params__")
WRAPPER_UPDATES = ("__dict__",)


def update_wrapper(wrapper: Any, wrapped: Any) -> Any:
    return wrapper


def cache(func: Any) -> Any:
    return func


_cmp_fns: list = []


class _Key:
    val: object
    fid: int

    def __init__(self, val: object, fid: int) -> None:
        self.val = val
        self.fid = fid

    def _cmp(self, other: "_Key") -> int:
        fn = _cmp_fns[self.fid]
        return fn(self.val, other.val)

    def __lt__(self, other: "_Key") -> bool:
        return self._cmp(other) < 0

    def __le__(self, other: "_Key") -> bool:
        return self._cmp(other) <= 0

    def __gt__(self, other: "_Key") -> bool:
        return self._cmp(other) > 0

    def __ge__(self, other: "_Key") -> bool:
        return self._cmp(other) >= 0

    def __eq__(self, other: Any) -> bool:
        if not isinstance(other, _Key):
            return False
        return self._cmp(other) == 0

    def __ne__(self, other: Any) -> bool:
        if not isinstance(other, _Key):
            return True
        return self._cmp(other) != 0


def cmp_to_key(cmp: Any) -> Callable[[Any], _Key]:
    """Turn a comparison function cmp(a,b)->int into a key function for sorted(key=...).

    The result matches CPython functools.cmp_to_key: `sorted(xs,
    key=cmp_to_key(cmp))` orders xs by cmp. See the module docstring for the
    implementation boundaries.
    """
    _cmp_fns.append(cmp)
    fid = len(_cmp_fns) - 1

    def key(v: object) -> _Key:
        return _Key(v, fid)

    return key
