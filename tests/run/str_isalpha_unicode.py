# Unicode 字母判定（0.952）：非 ASCII 走常见文字区块表。
print("中".isalpha())
print("中国".isalpha())
print("中1".isalpha())
print("中".isalnum())
print("ß".isalpha(), "α".isalpha(), "Ж".isalpha(), "あ".isalpha())
print("😀".isalpha(), "，".isalpha(), "1".isalpha())
print("a中".isalpha(), "abc".isalpha())

# --- expect ---
# True
# True
# False
# True
# True True True True
# False False False
# True True
