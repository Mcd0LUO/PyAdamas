# Class instance slice assignment passes a slice object to __setitem__ (compiler-issues #11).
class Arr:
    data: list[float]

    def __init__(self, vals: list[float]) -> None:
        self.data = vals

    def __setitem__(self, k, v) -> None:
        if isinstance(k, slice):
            st = k.start
            en = k.stop
            if st is not None and en is not None:
                i: int = st
                while i < en:
                    self.data[i] = v
                    i += 1
        else:
            self.data[k] = v


a = Arr([1.0, 2.0, 3.0, 4.0])
a[1:3] = 9.0
print(a.data)
a[0] = 5.0
print(a.data)

# --- expect ---
# [1.0, 9.0, 9.0, 4.0]
# [5.0, 9.0, 9.0, 4.0]
