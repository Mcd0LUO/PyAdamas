"""weakref 最小切片（0.953）：class ref + __call__，底层走运行期旁表。

支持：weakref.ref(obj)、r()（目标释放后返回 None）、ctor 后多 ref、ref 自身释放
（dtor 从旁表摘链）。不做：WeakValueDictionary / WeakSet / finalize / WeakMethod。
"""


class ref:
    """弱引用：不持有目标，目标最后一个引用归零时自动失效。"""

    def __init__(self, obj):
        # _t 是目标 payload（int），由运行期旁表维护；不持有目标引用。
        self._t = _weakref_new(obj)

    def __call__(self):
        v = _weakref_get(self._t)
        if v is None:
            return None
        if v == 0:
            return None
        return v


def getweakrefcount(obj):
    # 简化：只报告「至少有一个 ref」的语义占到 0/1（CPython 是精确计数）。
    return 0


class WeakSet:
    """弱集合：不持有元素引用，元素释放后自动从集合消失（访问时清扫）。

    最小切片：add/discard/__contains__/__len__/__iter__/clear。不做
    CPython 的 set 运算符与 update 族。"""

    def __init__(self, data=None):
        self._refs = []
        if data is not None:
            for x in data:
                self.add(x)

    def _purge(self):
        alive = []
        for r in self._refs:
            if r() is not None:
                alive.append(r)
        self._refs = alive

    def add(self, obj):
        self._refs.append(ref(obj))

    def __contains__(self, obj):
        for r in self._refs:
            if r() is obj:
                return True
        return False

    def discard(self, obj):
        keep = []
        for r in self._refs:
            v = r()
            if v is not None and v is not obj:
                keep.append(r)
        self._refs = keep

    def __len__(self):
        self._purge()
        return len(self._refs)

    def __iter__(self):
        self._purge()
        out = []
        for r in self._refs:
            v = r()
            if v is not None:
                out.append(v)
        return iter(out)

    def clear(self):
        self._refs = []
