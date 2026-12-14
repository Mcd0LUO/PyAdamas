# R59 T-COV cov-unk：混合元素 list 字面量 => list[unknown]（stage0 join 退化）。
# 元素所有权按各自静态类型（堆 retain / unknown RcIncUnknown / 标量不动），
# 下标读出静态类型 unknown，in 走通用 ListContains（key_kind=3）。


xs = ['a', 1, 2.5]
print('len', len(xs))
print('zero', xs[0])
print('one', xs[1])
print('has_a', 'a' in xs)
print('has_1', 1 in xs)
print('has_z', 'z' in xs)