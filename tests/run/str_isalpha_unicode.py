# Unicode letter detection: non-ASCII uses common script block tables.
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
