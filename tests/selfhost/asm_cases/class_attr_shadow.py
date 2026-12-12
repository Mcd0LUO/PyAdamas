# R60 cov-class：类属性被隐式字段遮蔽（方法里 self.x = ... 长出同名字段）：
# 构造时先把类属性当前值拷进字段（stage0 lower_construct 口径）。
class Shadow:
    level = 7

    def raise_level(self) -> None:
        self.level = self.level + 1

s: Shadow = Shadow()
print(s.level, Shadow.level)
s.raise_level()
print(s.level, Shadow.level)
print(Shadow().level)
