# class attributes (unannotated class-body assignments) read/write: class read, instance read,
# self read in methods, class write (stage0 __pa_cattr_<Cls>_<name> hidden global).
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
