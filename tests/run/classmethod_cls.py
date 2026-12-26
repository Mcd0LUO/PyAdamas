# classmethod cls: __name__ and cls() both use the actual runtime class (including instance calls).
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


print(P.cm(), P.cm2(), isinstance(P.make(), P))
print(Q.cm(), isinstance(Q.make(), Q))
print(Q.make().v)
p = P()
print(p.cm())

# --- expect ---
# P 7 True
# Q True
# 7
# P
