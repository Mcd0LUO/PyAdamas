# P0 负例：PEP 758 的 `except A, B as e:` 仍是非法写法（Python 2 遗留），
# 必须报语法错误并 fail-closed（stage0 cpp-final:src/syntax/stmt.cpp 同口径：提示加括号）。
try:
    print(1)
except ValueError, KeyError as e:
    print(e)
