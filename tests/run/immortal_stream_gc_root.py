# Regression: sys.stdout / sys.stderr are IMMORTAL (rc = INT64_MIN) objects, but they hang only on
# the C static array sys_stream_files -- neither in gc_globals nor on stack/registers, so GC
# root scanning cannot see them. Minor GC trial-deletion used "rc > 0 means alive" and freed them
# as garbage; the first write then crashed (object has no attribute 'write').
#
# Here we touch the standard streams so the file objects enter the young generation; then allocate enough
# heap objects to trigger minor GC; finally keep writing to stdout. Crashes before the fix, passes reliably after.
import sys

sys.stdout.flush()
sys.stderr.flush()

class Sym:
    kind: int
    name: str
    line: int

i: int = 0
while i < 120000:
    s: Sym = Sym()
    s.kind = 12
    s.name = "func_" + str(i)
    s.line = i
    i = i + 1

sys.stdout.write("alive\n")
print("ok")

# --- expect ---
# alive
# ok
