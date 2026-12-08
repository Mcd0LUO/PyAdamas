# expect: 'g' may not return a value on all paths
# 0.952：返回类型非 None 的函数必须所有路径都 return。
# 口径是保守的：函数体里有 yield / try / match / for 循环就整函数跳过（宁可漏报），
# 只对 return / raise / if-else 全分支这类能证明的形态报错。
def g(x: int) -> int:
    if x > 0:
        return x

print(g(-5))
