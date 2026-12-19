# str.translate(table)（0.952）：按码点查表替换/删除；table 值可为 str/None/int。
print("abc".translate({97: "x", 98: None}))
print("abc".translate({}))
print("abc".translate({97: 122}))
print("hello".translate({104: "H", 108: "L"}))
print("中a".translate({0x4E2D: "Z"}))
print(len("abc".translate({97: "xy"})))

# --- expect ---
# xc
# abc
# zbc
# HeLLo
# Za
# 4
