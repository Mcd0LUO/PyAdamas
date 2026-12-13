import pprint

# The entry has no tag directive. Its dependency requires a program-wide tag ABI.
print(pprint.pformat((1, 2)))
print(pprint.pformat(True))
print(pprint.pformat(None))
print("pyadamas$notamodule$v$0$ready")
# --- expect ---
# (1, 2)
# True
# None
# pyadamas$notamodule$v$0$ready
