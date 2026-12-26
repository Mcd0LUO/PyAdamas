# P35-B：异常展开期间，被调用函数的实参在进入调用方 except 之前随被调帧
# 释放（del 先于 caught）。CPython 3.13 因异常对象的 traceback 仍持有被调
# 帧（进而持有实参），实参析构被推迟到 except 结束、异常/traceback 清除后，
# 故 caught 先于 del。PyAdamas 当前不保留异常 traceback 帧
# （docs/reference/compatibility.md 异常/ traceback 限制），因此是确定性的提前释放；
# 普通用户代码无法经 traceback 访问该实参，不产生可观察的取值差异。
class D:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        print("del", self.tag)


def g(x: D) -> None:
    raise ValueError("boom")


try:
    g(D("arg"))
except ValueError:
    print("caught")
print("end")

# --- expect ---
# del arg
# caught
# end
