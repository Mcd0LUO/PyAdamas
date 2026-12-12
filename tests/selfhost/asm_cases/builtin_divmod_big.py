# R57 T-COV：内建 divmod 的 big 域 —— 两侧加宽到 big 后 pa_big_floordiv +
# pa_big_mod + tuple.new{big, big}。
a: big = 1180591620717411303424
b: big = 9223372036854775808
print(divmod(a, 7))
print(divmod(-a, 7))
print(divmod(b, 3))
print(divmod(7, a))
