# R46 canonical：纯 Python stdlib 源模块（pprint）—— 模块函数返回 str（unknown 形参）。
import pprint

d = {"b": 2, "a": 1}
print(pprint.pformat(d))
