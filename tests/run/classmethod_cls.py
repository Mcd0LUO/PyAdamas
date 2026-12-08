# classmethod 的 cls（0.954）：cls.__name__ 取运行期实际类（继承调用取子类）。
class P:
    v = 7

    @classmethod
    def cm(cls):
        return cls.__name__

    @classmethod
    def cm2(cls):
        return cls.v

    @classmethod
    def make(cls):
        return cls()


class Q(P):
    pass


print(P.cm(), P.cm2(), type(P.make()).__name__)
print(Q.cm())
p = P()
print(p.cm())

# --- expect ---
# P 7 P
# Q
# P
