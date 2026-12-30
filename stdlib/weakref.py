"""Minimal weakref support: weak references on top of a runtime side table.

Provides weakref.ref(obj), r(), getweakrefcount, WeakSet, WeakValueDictionary and
WeakKeyDictionary.
- WeakSet: add/discard/remove/pop/clear/update/copy plus the set algebra
  (difference/intersection/union/symmetric_difference with their *_update forms,
  issubset/issuperset/isdisjoint, and the | & - ^ operators with in-place
  versions).
- WeakValueDictionary: __setitem__/__getitem__/__delitem__/get/__contains__/
  __len__/__iter__/keys/values/items/pop/popitem/setdefault/update/clear/copy.
- WeakKeyDictionary: the same dict surface with weak keys and strong values.
- WeakValueDictionary/WeakKeyDictionary use parallel lists (linear lookup)
  instead of a dict/WeakMap, and purge released entries lazily on access.
- Not supported: ref callbacks, finalize, WeakMethod, proxy types and
  getweakrefs; the runtime has no callback or re-binding primitives.
"""


class ref:
    """Weak reference: does not own the target, which becomes None once released."""

    def __init__(self, obj):
        # _t holds the side-table node, not the target; plain refs to the same
        # target share that node.
        self._t = _weakref_new(obj)

    def __call__(self):
        v = _weakref_get(self._t)
        if v is None:
            return None
        if v == 0:
            return None
        return v


def getweakrefcount(obj) -> int:
    return _weakref_count(obj)


class _ContainerRef(ref):
    # A container entry is a weak reference with a cleanup callback; it does not
    # share a node with plain refs.
    def __init__(self, obj):
        self._t = _weakref_new(obj, False)


class _Missing:
    pass


_MISSING = _Missing()


class WeakSet:
    """Weak set: holds no element references; released elements vanish lazily on access."""

    def __init__(self, data=None):
        self._refs = []
        if data is not None:
            self.update(data)

    def _purge(self):
        alive = []
        for r in self._refs:
            if r() is not None:
                alive.append(r)
        self._refs = alive

    def add(self, obj):
        if obj not in self:
            self._refs.append(_ContainerRef(obj))

    def __contains__(self, obj):
        for r in self._refs:
            v = r()
            if v is not None and v == obj:
                return True
        return False

    def discard(self, obj):
        keep = []
        for r in self._refs:
            v = r()
            if v is not None and v != obj:
                keep.append(r)
        self._refs = keep

    def remove(self, obj):
        if obj not in self:
            raise KeyError(obj)
        self.discard(obj)

    def pop(self):
        self._purge()
        if len(self._refs) == 0:
            raise KeyError("pop from an empty WeakSet")
        r = self._refs.pop()
        v = r()
        while v is None:
            self._purge()
            if len(self._refs) == 0:
                raise KeyError("pop from an empty WeakSet")
            r = self._refs.pop()
            v = r()
        return v

    def __len__(self):
        self._purge()
        return len(self._refs)

    def __iter__(self):
        # Generator form: `list(ws)` depends on the generic materialization path
        # for an __iter__ that returns a generator (returning a list iterator
        # makes the list() builtin report cannot iterate over).
        self._purge()
        for r in self._refs:
            v = r()
            if v is not None:
                yield v

    def clear(self):
        self._refs = []

    def update(self, data):
        if isinstance(data, WeakSet):
            for r in data._refs:
                v = r()
                if v is not None:
                    self.add(v)
        else:
            for x in data:
                self.add(x)

    def copy(self) -> "WeakSet":
        out = WeakSet()
        for x in self:
            out.add(x)
        return out

    def difference(self, other) -> "WeakSet":
        out = self.copy()
        other_set = WeakSet(other)
        for x in other_set:
            out.discard(x)
        return out

    def difference_update(self, other):
        other_set = WeakSet(other)
        for x in other_set:
            self.discard(x)

    def intersection(self, other) -> "WeakSet":
        other_set = WeakSet(other)
        out = WeakSet()
        for x in self:
            if x in other_set:
                out.add(x)
        return out

    def intersection_update(self, other):
        other_set = WeakSet(other)
        keep = []
        for r in self._refs:
            v = r()
            if v is not None and v in other_set:
                keep.append(r)
        self._refs = keep

    def union(self, other) -> "WeakSet":
        out = self.copy()
        out.update(other)
        return out

    def symmetric_difference(self, other) -> "WeakSet":
        other_set = WeakSet(other)
        out = WeakSet()
        for x in self:
            if x not in other_set:
                out.add(x)
        for x in other_set:
            if x not in self:
                out.add(x)
        return out

    def symmetric_difference_update(self, other):
        tmp = self.symmetric_difference(other)
        self._refs = []
        for x in tmp:
            self.add(x)

    def issubset(self, other):
        other_set = WeakSet(other)
        for x in self:
            if x not in other_set:
                return False
        return True

    def issuperset(self, other):
        other_set = WeakSet(other)
        for x in other_set:
            if x not in self:
                return False
        return True

    def isdisjoint(self, other):
        other_set = WeakSet(other)
        for x in self:
            if x in other_set:
                return False
        return True

    def __or__(self, other):
        return self.union(other)

    def __and__(self, other):
        return self.intersection(other)

    def __sub__(self, other):
        return self.difference(other)

    def __xor__(self, other):
        return self.symmetric_difference(other)

    def __ior__(self, other):
        self.update(other)
        return self

    def __iand__(self, other):
        self.intersection_update(other)
        return self

    def __isub__(self, other):
        self.difference_update(other)
        return self

    def __ixor__(self, other):
        self.symmetric_difference_update(other)
        return self


class WeakValueDictionary:
    """Weak-value dict: values are not owned and entries vanish lazily on access.

    Values are kept in a parallel list of container refs rather than a dict: the
    type checker infers a dict value type from the constructor and would read
    `self._vals[k]()` as a Class(...) instantiation.
    """

    def __init__(self, data=None):
        self._ks = []
        self._vs = []
        if data is not None:
            for k in data:
                self[k] = data[k]

    def _idx(self, k):
        for i in range(len(self._ks)):
            if self._ks[i] == k:
                return i
        return -1

    def _purge(self):
        nk = []
        nv = []
        for i in range(len(self._ks)):
            if self._vs[i]() is not None:
                nk.append(self._ks[i])
                nv.append(self._vs[i])
        self._ks = nk
        self._vs = nv

    def __setitem__(self, k, v):
        i = self._idx(k)
        if i >= 0:
            self._vs[i] = _ContainerRef(v)
        else:
            self._ks.append(k)
            self._vs.append(_ContainerRef(v))

    def __getitem__(self, k):
        i = self._idx(k)
        if i < 0:
            raise KeyError(k)
        v = self._vs[i]()
        if v is None:
            raise KeyError(k)
        return v

    def __delitem__(self, k):
        i = self._idx(k)
        if i < 0:
            raise KeyError(k)
        self._ks.pop(i)
        self._vs.pop(i)

    def get(self, k, default: Any = None) -> Any:
        i = self._idx(k)
        if i < 0:
            return default
        v = self._vs[i]()
        if v is None:
            return default
        return v

    def __contains__(self, k):
        return self.get(k) is not None

    def __len__(self):
        self._purge()
        return len(self._ks)

    def __iter__(self):
        self._purge()
        for k in self._ks:
            yield k

    def keys(self):
        self._purge()
        out = []
        for k in self._ks:
            out.append(k)
        return out

    def values(self):
        self._purge()
        out = []
        for r in self._vs:
            out.append(r())
        return out

    def items(self):
        self._purge()
        out = []
        for i in range(len(self._ks)):
            out.append((self._ks[i], self._vs[i]()))
        return out

    def pop(self, k, default: Any = "__pyadamas_weakref_missing__") -> Any:
        i = self._idx(k)
        if i < 0:
            if default == "__pyadamas_weakref_missing__":
                raise KeyError(k)
            return default
        v = self._vs[i]()
        self._ks.pop(i)
        self._vs.pop(i)
        if v is None:
            if default == "__pyadamas_weakref_missing__":
                raise KeyError(k)
            return default
        return v

    def popitem(self):
        self._purge()
        if len(self._ks) == 0:
            raise KeyError("popitem(): dictionary is empty")
        k = self._ks.pop()
        r = self._vs.pop()
        v = r()
        return (k, v)

    def setdefault(self, k, default: Any = None) -> Any:
        i = self._idx(k)
        if i >= 0:
            v = self._vs[i]()
            if v is not None:
                return v
        self[k] = default
        return default

    def update(self, other: Any = None) -> None:
        if other is None:
            return
        for k in other:
            self[k] = other[k]

    def clear(self):
        self._ks = []
        self._vs = []

    def copy(self) -> "WeakValueDictionary":
        out = WeakValueDictionary()
        for i in range(len(self._ks)):
            v = self._vs[i]()
            if v is not None:
                out[self._ks[i]] = v
        return out


class WeakKeyDictionary:
    """Weak-key dict: keys are not owned and entries vanish lazily on access.

    Keys are held through _ContainerRef and values strongly; lookup is a linear
    scan over the parallel lists."""

    def __init__(self, data=None):
        self._ks = []
        self._vs = []
        if data is not None:
            for k in data:
                self[k] = data[k]

    def _idx(self, k):
        for i in range(len(self._ks)):
            v = self._ks[i]()
            if v is not None and (v is k or v == k):
                return i
        return -1

    def _purge(self):
        nk = []
        nv = []
        for i in range(len(self._ks)):
            if self._ks[i]() is not None:
                nk.append(self._ks[i])
                nv.append(self._vs[i])
        self._ks = nk
        self._vs = nv

    def __setitem__(self, k, v):
        i = self._idx(k)
        if i >= 0:
            self._vs[i] = v
        else:
            self._ks.append(_ContainerRef(k))
            self._vs.append(v)

    def __getitem__(self, k):
        i = self._idx(k)
        if i < 0:
            raise KeyError(k)
        return self._vs[i]

    def __delitem__(self, k):
        i = self._idx(k)
        if i < 0:
            raise KeyError(k)
        self._ks.pop(i)
        self._vs.pop(i)

    def get(self, k, default: Any = None) -> Any:
        i = self._idx(k)
        if i < 0:
            return default
        return self._vs[i]

    def __contains__(self, k):
        return self._idx(k) >= 0

    def __len__(self):
        self._purge()
        return len(self._ks)

    def __iter__(self):
        self._purge()
        for r in self._ks:
            v = r()
            if v is not None:
                yield v

    def keys(self):
        self._purge()
        out = []
        for r in self._ks:
            out.append(r())
        return out

    def values(self):
        self._purge()
        out = []
        for v in self._vs:
            out.append(v)
        return out

    def items(self):
        self._purge()
        out = []
        for i in range(len(self._ks)):
            out.append((self._ks[i](), self._vs[i]))
        return out

    def pop(self, k, default: Any = "__pyadamas_weakref_missing__") -> Any:
        i = self._idx(k)
        if i < 0:
            if default == "__pyadamas_weakref_missing__":
                raise KeyError(k)
            return default
        v = self._vs[i]
        self._ks.pop(i)
        self._vs.pop(i)
        return v

    def popitem(self):
        self._purge()
        if len(self._ks) == 0:
            raise KeyError("popitem(): dictionary is empty")
        r = self._ks.pop()
        v = self._vs.pop()
        return (r(), v)

    def setdefault(self, k, default: Any = None) -> Any:
        i = self._idx(k)
        if i >= 0:
            return self._vs[i]
        self[k] = default
        return default

    def update(self, other: Any = None) -> None:
        if other is None:
            return
        for k in other:
            self[k] = other[k]

    def clear(self):
        self._ks = []
        self._vs = []

    def copy(self) -> "WeakKeyDictionary":
        out = WeakKeyDictionary()
        for i in range(len(self._ks)):
            k = self._ks[i]()
            if k is not None:
                out[k] = self._vs[i]
        return out
