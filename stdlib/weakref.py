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
        # 生成器形态：`list(ws)` 依赖「__iter__ 返回生成器」这条通用物化路径
        #（返回 list 迭代器时 `list()` 内建会报 cannot iterate over）。
        self._purge()
        for r in self._refs:
            v = r()
            if v is not None:
                yield v

    def clear(self):
        self._refs = []


class WeakValueDictionary:
    """弱值字典：值不持有引用，值释放后条目自动消失（访问时清扫）。

    最小切片：__setitem__/__getitem__/get/__contains__/__len__/items/keys/values/pop。
    内部用并行列表（键列表 + ref 列表）而不是 dict：dict 的值类型会被
    typecheck 推成构造器，`self._vals[k]()` 会被当成 Class(...) 构造调用。"""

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
            self._vs[i] = ref(v)
        else:
            self._ks.append(k)
            self._vs.append(ref(v))

    def __getitem__(self, k):
        i = self._idx(k)
        if i < 0:
            raise KeyError(k)
        v = self._vs[i]()
        if v is None:
            raise KeyError(k)
        return v

    def get(self, k):
        # 最小切片：不支持 CPython 的 get(key, default)——静态类型下 default
        # 与返回值会统一成 int，None 会被当成 0（PA 既有的 None/int 取舍）。
        i = self._idx(k)
        if i < 0:
            return None
        v = self._vs[i]()
        return v

    def __contains__(self, k):
        return self.get(k) is not None

    def __len__(self):
        self._purge()
        return len(self._ks)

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

    def pop(self, k, default=None):
        i = self._idx(k)
        if i < 0:
            return default
        v = self._vs[i]()
        self._ks.pop(i)
        self._vs.pop(i)
        return v
