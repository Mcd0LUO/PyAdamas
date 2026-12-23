# P35-B：list/tuple 元素按存储顺序前向释放（runtime/rt_list.c
# list_destroy 从 i=0 遍历；tuple 同口径），dict 按条目“先键后值”释放。
# CPython 3.13 的 list/tuple 析构为逆序（最后一个元素先释放）；dict 键值
# 次序以实际版本为准（本仓实测与 CPython 3.13 均为键、值）。容器元素间
# 的析构次序不属于语言承诺；本用例固定当前确定性实现。
class D:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        print("del", self.tag)


xs = [D("la"), D("lb"), D("lc")]
print("list-body")
xs = None

ts = (D("ta"), D("tb"))
print("tuple-body")
ts = None

d: dict[D, D] = {}
d[D("ka")] = D("va")
d[D("kb")] = D("vb")
print("dict-body")
d = None
print("end")

# --- expect ---
# list-body
# del la
# del lb
# del lc
# tuple-body
# del ta
# del tb
# dict-body
# del ka
# del va
# del kb
# del vb
# end
