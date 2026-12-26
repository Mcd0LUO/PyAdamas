
import defaults
def invoke(flag: bool) -> int:
    callback = defaults.one
    if flag:
        callback = defaults.two
    return callback()
print(invoke(False), invoke(True))
cb = defaults.text
print(defaults.text(), cb())

# --- expect ---
# 11 22
# %0041 %0041
