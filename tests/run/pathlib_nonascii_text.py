# Path.read_text non-ASCII text semantics: len()/index/slice/compare work on codepoints (fixed).
# Baseline bug: read_text wrote the UTF-8 byte count into str's codepoint field, so len() gave 17 instead of 11 and
# s[i] landed mid-multibyte sequence. read_bytes is still byte semantics (pub == len).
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

# read_bytes is unaffected by the text fix: byte count (pub == len == 17).
rb = p.read_bytes()
print(len(rb), rb[0], rb[1], rb[2])

# Aligned with file text-mode reading of the same file (file text reading goes through the iconv decode path).
f = open(p, "r")
t = f.read()
f.close()
print(len(t), t == s)

# Non-ASCII in short strings (SSO, <=7 bytes) also counts codepoints.
p.write_text("é", encoding="utf-8")
s2 = p.read_text()
print(len(s2), repr(s2), repr(s2[0]))

# Pure ASCII regression anchor (must be 11 before and after the fix).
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
