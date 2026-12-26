# container equality (list/tuple/dict/range ==/!=, stage0 lower_container_eq)
a: list[int] = [1, 2]
b: list[int] = [1, 2]
print(a == b, a != b)
s1: list[str] = ["x"]
s2: list[str] = ["x"]
print(s1 == s2)
n1: list[list[int]] = [[1], [2]]
n2: list[list[int]] = [[1], [2]]
print(n1 == n2, n1 != n2)
t1 = (1, 2)
t2 = (1, 2)
print(t1 == t2, t1 != t2)
tv = (1, "a")
tv2 = (1, "a")
print(tv == tv2)
lt = [1]
tp = (1,)
print(lt == tp, lt != tp)
d1: dict[str, int] = {"a": 1}
d2: dict[str, int] = {"a": 1}
print(d1 == d2, d1 != d2)
ds1: dict[str, str] = {"k": "v"}
ds2: dict[str, str] = {"k": "v"}
print(ds1 == ds2)
r1 = range(1, 5)
r2 = range(1, 5)
print(r1 == r2, r1 != r2)
nd1: dict[str, list[int]] = {"a": [1]}
nd2: dict[str, list[int]] = {"a": [1]}
print(nd1 == nd2, nd1 != nd2)
nn1: list[list[str]] = [["x"]]
nn2: list[list[str]] = [["x"]]
print(nn1 == nn2)
tt1 = (1, 2)
tt2 = (1, 2)
print(tt1 == tt2)
bb1: list[bool] = [True]
bb2: list[bool] = [False]
print(bb1 == bb2, bb1 != bb2)
