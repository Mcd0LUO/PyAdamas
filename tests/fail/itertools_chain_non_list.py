# expect: itertools.chain 实参必须是 list
# chain 的原生运行时按 list 头读取元素；generator 等非 list 实参必须在
# 编译期 fail-closed，不能静默把生成器帧当成列表并产出错误结果。
import itertools


def source():
    yield 1


print(list(itertools.chain(source(), [2])))
