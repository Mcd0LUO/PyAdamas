# module class __iter__ returning unknown (object) -> AnyIterList +
# list[unknown] for loop (same shape as ConfigParser iteration fixture).
import configparser

c = configparser.ConfigParser()
c.read_string("[one]\na = 1\n")
for name in c:
    print(name)

