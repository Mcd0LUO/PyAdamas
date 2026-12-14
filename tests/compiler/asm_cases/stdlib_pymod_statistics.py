# R46 canonical：纯 Python stdlib 源模块（statistics）—— func 类型带 kwonly/default 标记。
import statistics

xs: list[float] = [1.0, 2.0, 3.0, 4.0]
print(statistics.mean(xs))
print(statistics.median(xs))
