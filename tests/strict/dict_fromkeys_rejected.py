# expect: unbound method 'dict.fromkeys()' is not supported by the code generator
# 静默错值防护（0.952）：内建类型名上的「未绑定方法」调用（`dict.fromkeys`、
# `int.bit_length`、`str.capitalize` …）原来落到「类型上的未绑定方法」分支，
# 类型是 unknown、降级静默产出 None —— 不崩、不报错、结果错。现在明确拒绝。
print(dict.fromkeys(['a', 'b']))
