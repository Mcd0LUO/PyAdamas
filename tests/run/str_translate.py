# str.translate(table) : replace/delete by codepoint table lookup; table values may be str/None/int.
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
