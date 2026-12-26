# expect: unsupported: float() on Value
# Negative case (P0-C): class instance -> float must fail at compile time (used to pass bits through).
class Value:
    def __init__(self, v: float) -> None:
        self.v = v

x: float = float(Value(3.0))
