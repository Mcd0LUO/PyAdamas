# R52 cover1 canonical：模块类 __iter__ 返回 unknown（object）→ AnyIterList +
# list[unknown] 的 for 循环（与 tests/run/393 的 ConfigParser 迭代同形）。
import configparser

c = configparser.ConfigParser()
c.read_string("[one]\na = 1\n")
for name in c:
    print(name)

