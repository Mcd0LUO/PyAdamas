# str.isascii() (previously missing from the method table)
s = "abc"
t = "abc\u00e9"
e = ""
print(s.isascii(), t.isascii(), e.isascii())

# --- expect ---
# True False True
