# expect: unsupported: int() on Value
# Negative case (P0-C): class instance -> int must fail at compile time.
class Value:
    def __init__(self, v: float) -> None:
        self.v = v

print(int(Value(3.0)))
