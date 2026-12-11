# R48 P0：类的 dunder 槽表第 4 项（__del__）与 pa_has_del_classes 强符号。
# 有 __del__ 的类：.Lvtdun 的 del_slot 是该方法的 vtable 槽号；模块级还要发
# pa_has_del_classes 数据符号（rt_del.c 弱定义的覆盖）。
class Fine:
    def __init__(self, x: int) -> None:
        self.x = x

    def __del__(self) -> None:
        print("del", self.x)


class AlsoFine:
    def __del__(self) -> None:
        print("also")


a = Fine(7)
b = AlsoFine()
print("body")
