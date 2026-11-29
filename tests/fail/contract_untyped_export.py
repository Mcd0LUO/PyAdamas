# expect: 契约
# pyadamas: strict-contract
# 0.868（M1）：导出函数形参没有类型 → 静态边界契约报错。
def pick(x):
    return x
