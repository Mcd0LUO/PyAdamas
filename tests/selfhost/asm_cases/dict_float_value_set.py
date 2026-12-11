# R47 P0：空 dict[str, float] 注解 + 写入 + 读回（写路径正常，读路径曾不逐字节）。
d: dict[str, float] = {}
d["k"] = 2.5
print(d["k"])
