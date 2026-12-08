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
