# R17（selfhost6）：跨模块导出面类型收敛的运行时对拍。
# lib.py 的 first_token 依赖 ① 分支合并定型，tag_all 依赖 ② 生成器表达式
# 重查收敛；基线在 build 的非入口模块阶段就报契约错误。
from lib import first_token, tag_all, use

print(first_token('ab cd'))
print(first_token('x y z'))
print(tag_all(['x', 'y']))
print(use())

# --- expect ---
# ab
# x
# ['x!', 'y!']
# ['a!']
