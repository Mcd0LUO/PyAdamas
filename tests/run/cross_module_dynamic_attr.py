from string import Template
import argparse

t = Template("x = $value")
o: object = t
print(hasattr(o, "marker"))
setattr(o, "marker", 5)
print(o.marker)
setattr(o, "marker", 6)
print(o.marker + 1)
print(getattr(o, "marker"), hasattr(o, "marker"))
print(t.substitute(value="ok"))

p = argparse.ArgumentParser(prog="t")
po: object = p
setattr(po, "marker", 7)
print(po.marker, po.exit_on_error, po.add_help)

class Local:
    def __init__(self) -> None:
        self.flag = True
        self.rate = 1.5

lf = Local()
lo: object = lf
print(lo.flag, lo.rate)

# --- expect ---
# False
# 5
# 7
# 6 True
# x = ok
# 7 True True
# True 1.5
