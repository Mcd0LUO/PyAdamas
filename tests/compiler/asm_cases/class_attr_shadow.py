# class attribute shadowed by implicit field (self.x = ... in a method creates a same-named field):
# constructor first copies the current class attribute value into the field (stage0 lower_construct).
class Shadow:
    level = 7

    def raise_level(self) -> None:
        self.level = self.level + 1

s: Shadow = Shadow()
print(s.level, Shadow.level)
s.raise_level()
print(s.level, Shadow.level)
print(Shadow().level)
