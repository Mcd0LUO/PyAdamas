# Class instance slicing goes through __getitem__ with a slice object (isinstance and .start/.stop/.step).
class Arr:
    data: list[float]

    def __init__(self) -> None:
        self.data = [1.0, 2.0, 3.0]

    def __getitem__(self, k):
        if isinstance(k, slice):
            print("fields", k.start, k.stop, k.step)
            print("none", k.start is None, k.stop is None, k.step is None)
            return self.data[k.start:k.stop]
        return self.data[k]


a = Arr()
print(a[0:2])
print(a[1])
print(isinstance(slice(1, 2), slice), isinstance(a, slice))

s = slice(1, 2)
print("s", s.start, s.stop, s.step)
s1 = slice(3)
print("s1", s1.start, s1.stop, s1.step)
s2 = slice(None, 2)
print("s2", s2.start, s2.stop, s2.step)
s3 = slice(1, None, 2)
print("s3", s3.start, s3.stop, s3.step)
print("check", s.start is not None, s2.start is None, s3.stop is None)
k = slice(1, 3)
print("sub", a.data[k.start:k.stop])
print(a[:])

# --- expect ---
# fields 0 2 None
# none False False True
# [1.0, 2.0]
# 2.0
# True False
# s 1 2 None
# s1 None 3 None
# s2 None 2 None
# s3 1 None 2
# check True True True
# sub [2.0, 3.0]
# fields None None None
# none True True True
# [1.0, 2.0, 3.0]
