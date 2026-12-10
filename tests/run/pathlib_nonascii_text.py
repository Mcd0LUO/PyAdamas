# Path.read_text 的非 ASCII 文本语义：len()/下标/切片/比较按码点（R17 修复）。
# 基线 bug：read_text 把 UTF-8 字节数写进 str 的码点字段，len() 得 17 而非 11，
# s[i] 落在多字节序列中间。read_bytes 仍是字节语义（pub == len）。
import os
import tempfile
from pathlib import Path

d = tempfile.mkdtemp()
p = Path(d) / "note.txt"
text = "第一行\nsecond\n"
p.write_text(text, encoding="utf-8")

s = p.read_text(encoding="utf-8")
print(len(s))
print(repr(s))
print(repr(s[0]), repr(s[1]), repr(s[2]))
print(repr(s[-3]), repr(s[-2]), repr(s[-1]))
print(repr(s[0:3]), repr(s[3:7]), repr(s[-7:-3]))
print(repr(s[::2]))
print(repr(s[::-1]))
print(s == text, s != "第二行\nsecond\n")
print("第一行" in s, "第二行" in s)
print(s.startswith("第一"), s.endswith("行\n"))
print(s.find("second"), s.count("\n"))
print(s.splitlines())
print(repr("|".join(s.split("\n"))))

# read_bytes 不受文本修复影响：字节数（pub == len == 17）。
rb = p.read_bytes()
print(len(rb), rb[0], rb[1], rb[2])

# 与 file 文本模式读同一文件对齐（file 的文本读走 iconv 解码路径）。
f = open(p, "r")
t = f.read()
f.close()
print(len(t), t == s)

# 短串（SSO，<=7 字节）里的非 ASCII 同样按码点。
p.write_text("é", encoding="utf-8")
s2 = p.read_text()
print(len(s2), repr(s2), repr(s2[0]))

# 纯 ASCII 回归锚点（修复前后都必须是 11）。
p.write_text("alpha\nbeta\n", encoding="utf-8")
print(len(p.read_text()))

p.unlink()
os.rmdir(d)

# --- expect ---
# 11
# '第一行\nsecond\n'
# '第' '一' '行'
# 'n' 'd' '\n'
# '第一行' '\nsec' 'seco'
# '第行scn\n'
# '\ndnoces\n行一第'
# True True
# True False
# True False
# 4 2
# ['第一行', 'second']
# '第一行|second|'
# 17 231 172 172
# 11 True
# 1 'é' 'é'
# 11
