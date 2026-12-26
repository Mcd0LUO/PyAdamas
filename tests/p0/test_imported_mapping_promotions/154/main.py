
import pa_values_lib as lib
src: dict[int, int] = {1: 5}
print(lib.take(src), lib.widened(src)[1], src[1])
print(lib.Reader().read(src))
funcs = [lib.take]
print(funcs[0](src))
def nested(d: dict[int, int]) -> float:
    bias = 1.5
    def callback(a: dict[int, float]) -> float:
        return a[1] + bias
    return callback(d)
print(nested(src))

# --- expect ---
# 5.0 5.0 5
# 5.0
# 5.0
# 6.5
