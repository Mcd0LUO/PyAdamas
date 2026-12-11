# R46 canonical：纯 Python stdlib 源模块（textwrap）—— 模块函数值间接调用 + 默认实参补全。
import textwrap

print(textwrap.dedent("    a\n      b\n"))
print(textwrap.fill("the quick brown fox", 9))
