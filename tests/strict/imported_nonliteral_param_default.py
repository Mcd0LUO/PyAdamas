# expect: default value of 'x' is not a literal constant
# 0.727：导入函数的**非字面量默认值**与字段初值同源（接口 tag 6 解码 bug），
# 之前调用点静默传 None/0；现在 build 期明确拒绝。
from helper_nonlit.base import f

print(f())
