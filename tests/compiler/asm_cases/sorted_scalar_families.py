# sorted element kind surface -- str/float/big each pass pa_sorted_list
# kind argument (2/1/4); big's third arg is type descriptor "b".
ws: list[str] = ["bb", "a", "ccc"]
print(sorted(ws))
fs: list[float] = [2.5, -1.5, 0.5]
print(sorted(fs))
bs: list[big] = [3, 1180591620717411303424, 1]
print(sorted(bs))
