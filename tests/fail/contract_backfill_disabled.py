# expect: 契约
# pyadamas: strict-contract
# 0.869（M1b）：严格契约模式关闭调用点单态回填 —— 未标注形参即使有调用点也不能被猜成 int。
def f(x):
    return x

print(f(1))
