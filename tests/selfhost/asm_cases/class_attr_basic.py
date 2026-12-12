# R60 cov-class：类属性（类体无标注赋值）读/写：类名读、实例读、方法内
# self 读、类名写（stage0 __pa_cattr_<Cls>_<name> 隐藏全局）。
class C:
    name = "base"
    timeout = 30

    def show(self) -> int:
        return self.timeout

c: C = C()
print(C.name, C.timeout)
print(c.name, c.timeout, c.show())
C.timeout = 40
print(C.timeout, c.timeout, c.show())
