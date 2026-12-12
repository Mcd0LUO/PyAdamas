# R56 covunk：sorted 的元素 kind 面 —— str/float/big 各自走 pa_sorted_list 的
# kind 实参（2/1/4）；big 的第三实参是类型描述串 "b"。
ws: list[str] = ["bb", "a", "ccc"]
print(sorted(ws))
fs: list[float] = [2.5, -1.5, 0.5]
print(sorted(fs))
bs: list[big] = [3, 1180591620717411303424, 1]
print(sorted(bs))
