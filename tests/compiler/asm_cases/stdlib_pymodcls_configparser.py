# canonical: module class configparser.ConfigParser -- kwonly constructor defaults + methods (inherited base slots).
import configparser

c = configparser.ConfigParser()
c.add_section("s")
c.set("s", "k", "v")
print(c.get("s", "k"))
print(c.sections())
print(c.has_section("s"), c.has_section("no"))
print(c.options("s"))
