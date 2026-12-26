# Nested container element domain promotion: parameters/assignment/fields/returns/literals and runtime string keys.
def total(d: dict[str, list[float]]) -> bool:
    return d["a"][0] == 3.0
src: dict[str, list[int]] = {"a": [3]}
print(total(src))
print(src["a"][0] == 3)
rows_src: list[list[int]] = [[4]]
def rows(x: list[list[float]]) -> bool:
    return x[0][0] == 4.0
print(rows(rows_src))
dst: dict[str, list[float]] = src
print(dst["a"][0] == 3.0)
rows_dst: list[list[float]] = rows_src
print(rows_dst[0][0] == 4.0)
class Box:
    def __init__(self) -> None:
        self.rows: list[list[float]] = []
box = Box()
box.rows = rows_src
print(box.rows[0][0] == 4.0)
dd: dict[str, dict[str, int]] = {"x": {"y": 5}}
def dtotal(m: dict[str, dict[str, float]]) -> bool:
    return m["x"]["y"] == 5.0
print(dtotal(dd))
ld: list[dict[str, int]] = [{"k": 6}]
def ltotal(v: list[dict[str, float]]) -> bool:
    return v[0]["k"] == 6.0
print(ltotal(ld))
lit_d: dict[str, list[float]] = {"a": [7]}
print(lit_d["a"][0] == 7.0)
lit_rows: list[list[float]] = [[8]]
print(lit_rows[0][0] == 8.0)
def takes(d: dict[str, list[float]]) -> bool:
    return d["a"][0] == 9.0
print(takes({"a": [9]}))
print(rows([[4]]))
def dynamic_keys() -> bool:
    k = "a" + "b"
    src2: dict[str, list[int]] = {k: [1, 2]}
    dst2: dict[str, list[float]] = src2
    dst2[k].append(3.0)
    return len(dst2[k]) == 3 and dst2[k][0] == 1.0
print(dynamic_keys())
def make_rows() -> list[list[float]]:
    r: list[list[int]] = [[10]]
    return r
print(make_rows()[0][0] == 10.0)
def tuple_rows(xs: list[tuple[float, float]]) -> bool:
    return xs[0][0] == 1.0
trows: list[tuple[int, int]] = [(1, 2)]
print(tuple_rows(trows))
tup: tuple[list[float], tuple[float, float]] = ([5], (6, 7))
print(tup[0][0] == 5.0 and tup[1][0] == 6.0)

# --- expect ---
# True
# True
# True
# True
# True
# True
# True
# True
# True
# True
# True
# True
# True
# True
# True
# True
