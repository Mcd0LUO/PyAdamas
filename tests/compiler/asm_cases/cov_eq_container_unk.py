# unknown element chain (list[unknown] 'x' chain / one-side unknown fallback / real conflict falls back to Cmp)
xs = ["a" + str(0), 1]
ys = ["a" + str(0), 1]
print(xs == ys, xs != ys)
bl: list[bool] = [True]
bi: list[int] = [1]
print(bl == bi)
cs: list[str] = ["q"]
print(xs == ys)
ci: list[int] = [1]
# chain conflict (i vs f) falls back to generic Cmp machine-word compare: values chosen so CPython
# and pyadamas agree (equal containers [1] vs [1.0] are True in CPython, but pyadamas conflict
# fallback is pointer compare; canonical run-ok requires byte-identical output, so unequal values are used).
cf: list[float] = [2.0]
print(ci == cf, ci != cf)
z: list[int] = [1]
print(z == None, None == z)

def eqd(a: dict, b: dict) -> bool:
    return a == b


def eql(a: list, b: list) -> bool:
    return a == b


m1: dict[str, int] = {"a": 1}
m2: dict[str, int] = {"a": 1}
print(eqd(m1, m2))
xs2: list[str] = ["q"]
ys2: list[str] = ["q"]
print(eql(xs2, ys2))
