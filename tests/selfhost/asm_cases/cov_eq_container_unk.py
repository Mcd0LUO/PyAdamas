# R60 cov-eq：unknown 元素链（list[unknown] 'x' 链 / 一侧未知降级 / 真冲突回退 Cmp）
xs = ["a" + str(0), 1]
ys = ["a" + str(0), 1]
print(xs == ys, xs != ys)
bl: list[bool] = [True]
bi: list[int] = [1]
print(bl == bi)
cs: list[str] = ["q"]
print(xs == ys)
ci: list[int] = [1]
cf: list[float] = [1.0]
print(ci == cf, ci != cf)
z: list[int] = [1]
print(z == None, None == z)
