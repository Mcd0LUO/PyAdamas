# class dunder slot table item 4 (__del__) and strong pa_has_del_classes symbol.
# class with __del__: .Lvtdun del_slot is the method's vtable slot; module level also emits
# the pa_has_del_classes data symbol (overrides the weak definition in rt_del.c).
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
