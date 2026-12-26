# P35-B：在 A 的 __del__ 里把最后一个引用交给 B（B 也有 __del__）。
# 当前实现用全局“正在执行 __del__”重入闸（runtime/rt_del.c 的
# pa_in_user_del；rt_core.c 归零慢路径同样检查），因此 B 的用户析构被跳过，
# 但 B 的字段/缓冲仍按普通释放路径回收，不存在漏释放内存或重复析构。
# CPython 3.13 会在 A 的析构级联中正常调用 B.__del__；这是已声明差异
# （docs/reference/language.md「__del__」、docs/reference/compatibility.md 内存回收行）。
class Inner:
    def __del__(self) -> None:
        print("inner-del")


class Outer:
    def __init__(self) -> None:
        self.inner = Inner()

    def __del__(self) -> None:
        print("outer-del")
        self.inner = None


o = Outer()
print("body")
o = None
print("end")

# --- expect ---
# body
# outer-del
# end
