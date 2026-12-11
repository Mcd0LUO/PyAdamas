# R48 canonical：模块类 configparser.ConfigParser —— 构造 kwonly 默认 + 方法（含基类继承槽）。
import configparser

c = configparser.ConfigParser()
c.add_section("s")
c.set("s", "k", "v")
print(c.get("s", "k"))
print(c.sections())
print(c.has_section("s"), c.has_section("no"))
print(c.options("s"))
