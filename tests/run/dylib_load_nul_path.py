# dylib.load rejects embedded NUL bytes in paths instead of truncating at C string boundary.
import dylib

for p in ("a\0b", "\0", "./x\0.so", "中文\0.so"):
    try:
        dylib.load(p)
        print("loaded")
    except ValueError as e:
        print("ValueError", str(e))
# --- expect ---
# ValueError embedded null byte
# ValueError embedded null byte
# ValueError embedded null byte
# ValueError embedded null byte
