# tomllib: TOML v1.0.0 parsing, load() via BytesIO/file, and decode error cases
import io
import os
import tempfile
import tomllib

doc = """
# Top-level comment
title = "TOML \\u4e2d\\U0001F600"
plain = 'C:\\Users\\no_escape'
ml_basic = \"\"\"
hello \\
   world \"\"ok\"\"!\"\"\"
ml_lit = '''
line1
''still lit''
'''
flag_t = true
flag_f = false
dec = 1_000
neg = -42
pos = +7
min_i64 = -9223372036854775808
max_i64 = 9223372036854775807
hx = 0xdead_beef
oc = 0o7_5_5
bn = 0b1101_0110
flt = 3.141_59
exp_f = 1e+3
inf_p = +inf
inf_n = -inf
nan_v = nan
d = 2024-02-29
dt_local = 2024-02-29T12:30:45.123456
dt_space = 2024-02-29 08:09:10
dt_off = 1979-05-27T07:32:00-07:00
dt_z = 1979-05-27t07:32:00.5z
lt = 07:32:00.12
arr = [1, 2, 3, ]
inline = { a = 1, b = { c = "ok" } }
fruit.apple.color = "red"
fruit.apple.taste = "sweet"

[server]
host = "127.0.0.1"
ports = [8000, 8001, 8002]

[server.tls]
enabled = false

[[products]]
name = "Hammer"
sku = 738594937

[[products]]

[[products]]
name = "Nail"
sku = 284758393

[products.meta]
box = true
"""

data = tomllib.loads(doc)
print(data["title"])
print(data["plain"])
print(data["ml_basic"])
print(data["ml_lit"])
print(data["flag_t"], data["flag_f"])
print(data["dec"], data["neg"], data["pos"])
print(data["min_i64"], data["max_i64"])
print(data["hx"], data["oc"], data["bn"])
print(data["flt"], data["exp_f"], data["inf_p"], data["inf_n"], data["nan_v"])
print(data["d"])
print(data["dt_local"])
print(data["dt_space"])
print(data["dt_off"])
print(data["dt_z"])
print(data["lt"])
print(data["arr"])
print(data["inline"])
print(data["fruit"])
print(data["server"])
print(data["products"])

# load() from io.BytesIO
bio = io.BytesIO(b"k = 42\r\ns = \"hi\"\r\n")
print(tomllib.load(bio))

# load() from binary file on disk
fd, p = tempfile.mkstemp(prefix="pa_toml_", suffix=".toml")
os.close(fd)
wf = open(p, "wb")
wf.write("name = 'disk'\nnum = 9\n")
wf.close()
rf = open(p, "rb")
print(tomllib.load(rf))
rf.close()
os.remove(p)

# Custom parse_float
def tag_float(s: str) -> str:
    return "F:" + s

pf = tomllib.loads("x = 1.50\ny = inf", parse_float=tag_float)
print(pf["x"], pf["y"])

# Error cases must all raise TOMLDecodeError
bad_cases: list[str] = [
    "a = 1\na = 2",
    "a.b = 1\n[a]",
    "a.b.c = 1\n[a.b]",
    "[a]\nx = 1\n[a]\ny = 2",
    "[a.b]\nx = 1\n[a]\nb.y = 2",
    "a = { x = 1 }\na.y = 2",
    "a = { x = 1, }",
    "a = { x = 1\ny = 2 }",
    "a = [{ x = 1 }]\n[[a]]",
    "a = 01",
    "a = 0x+1",
    "a = +0xff",
    "a = 1__2",
    "a = 1_",
    "a = 9223372036854775808",
    "a = -9223372036854775809",
    "a = 'bare\rcr'",
    'a = "\\uD800"',
    'a = """""""six"""""""',
    "a = 2023-02-29",
    "a = 2024-01-01T00:00:00+25:00",
    "a = 25:00:00",
]
ok_errs = 0
for bad in bad_cases:
    try:
        tomllib.loads(bad)
        print("UNEXPECTED OK:", bad)
    except tomllib.TOMLDecodeError:
        ok_errs += 1
print("errors:", ok_errs == len(bad_cases), ok_errs)

# --- expect ---
# TOML 中😀
# C:\Users\no_escape
# hello world ""ok""!
# line1
# ''still lit''
# 
# True False
# 1000 -42 7
# -9223372036854775808 9223372036854775807
# 3735928559 493 214
# 3.14159 1000.0 inf -inf nan
# 2024-02-29
# 2024-02-29T12:30:45.123456
# 2024-02-29T08:09:10
# 1979-05-27T07:32:00-07:00
# 1979-05-27T07:32:00.500000Z
# 07:32:00.120000
# [1, 2, 3]
# {'a': 1, 'b': {'c': 'ok'}}
# {'apple': {'color': 'red', 'taste': 'sweet'}}
# {'host': '127.0.0.1', 'ports': [8000, 8001, 8002], 'tls': {'enabled': False}}
# [{'name': 'Hammer', 'sku': 738594937}, {}, {'name': 'Nail', 'sku': 284758393, 'meta': {'box': True}}]
# {'k': 42, 's': 'hi'}
# {'name': 'disk', 'num': 9}
# F:1.50 F:inf
# errors: True 22
