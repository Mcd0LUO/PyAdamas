# expect: unsupported: unexpected keyword argument 'z'
class C:
    def f(self, x: int, *, y: int = 2) -> int:
        return x + y

c: C = C()
print(c.f(1, z=3))
