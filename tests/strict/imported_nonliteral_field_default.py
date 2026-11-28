# expect: non-literal default of imported field 's' is not supported yet
# 0.727：导入基类的**非字面量字段初值**曾经被接口解码 bug 当成 None 静默写进字段
# （heap 类型的字段会直接段错误）；现在恢复为 build 期明确拒绝。
from helper_nonlit.base import Base


class Sub(Base):
    pass


s = Sub()
print(s.s)
