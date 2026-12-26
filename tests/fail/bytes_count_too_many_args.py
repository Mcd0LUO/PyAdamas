# expect: unsupported: bytes.count arity
# bytes.count accepts at most three optional range args; a fourth is rejected during lowering.
print(b"abc".count(b"a", 0, 3, 1))
