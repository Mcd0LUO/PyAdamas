# expect: unsupported: bytes.count arity
# count 的可选区间参数最多三个；第四个参数在 lower 阶段拒绝。
print(b"abc".count(b"a", 0, 3, 1))
