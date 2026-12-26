"""str.count(sub[, start[, end]]) CPython codepoint-index semantics (3-arg form).

Covers: negative index / start>end / out of bounds / empty substring (end-start+1 count) / overlapping match /
multibyte UTF-8 (codepoint index externally, byte matching internally). Output matches CPython byte-for-byte.
"""
s = "abcabcabc"
print(s.count("abc"))
print(s.count("abc", 1))
print(s.count("abc", 0, 4))
print(s.count("abc", -3))
print(s.count("abc", -2, -1))
print(s.count("b", 2, 8))
print(s.count("b", 2, 1))
print(s.count("b", 100))
print(s.count("b", -100, 100))
print(s.count("b", 3, 3))
print(s.count("", 2, 5))
print(s.count("", 9))
print(s.count("", 10))
print(s.count("", -1))
print(s.count("", 5, 2))
o = "aaaa"
print(o.count("aa"))
print(o.count("aa", 1))
print(o.count("aa", 0, 2))
print(o.count("", 0, 0))
u = "あいうあい"
print(u.count("あ"))
print(u.count("あ", 1))
print(u.count("あ", 1, 4))
print(u.count("い", -2))
print(u.count("い", 0, -1))
print(u.count("", 2, 4))
print(u.count("あいう"))

# --- expect ---
# 3
# 2
# 1
# 1
# 0
# 2
# 0
# 0
# 3
# 0
# 4
# 1
# 0
# 2
# 0
# 2
# 1
# 1
# 1
# 2
# 1
# 1
# 1
# 1
# 3
# 1
