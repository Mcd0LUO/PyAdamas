# 0.551: type resolution for `from io import StringIO` in project code (check side must recognize it too).
from io import StringIO

s: StringIO = StringIO()
s.write("ab")
print(s.getvalue())

# --- expect ---
# ab
