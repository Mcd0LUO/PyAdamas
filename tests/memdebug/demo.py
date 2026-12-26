# demo.py -- prove PYADAMAS_CANARY / PYADAMAS_GUARD really catch heap out-of-bounds writes.
#
# Usage (from repo root):
#   PYADAMAS_CANARY=1 build/lead/pyadamas build --rebuild -o /tmp/demo tests/memdebug/demo.py
#   PYADAMAS_CANARY=1 /tmp/demo        # -> panic on free, pointing at the stomped canary
#   PYADAMAS_GUARD=1 ...               # -> SIGSEGV at the out-of-bounds write
#   no switches ...                    # -> out-of-bounds write silently passes (blind spot)
#
# Layout: heap string with len=63 has payload = sizeof(PyAdamasStr)+len+1 = 104 bytes,
# data area sits at payload+40, data[63] is the trailing NUL, **data[64] is exactly the first
# byte past the object** (first canary guard byte / gap before the guard page).
import os
import sys

cimport memdbg as m

length = 63
s = "A" * length
print("len", len(s))

guard = os.getenv("PYADAMAS_GUARD")
if guard is not None and guard != "0":
    # guard mode: write 40 bytes, guaranteed to cross the gap and hit the PROT_NONE page.
    m.stomp(s, length + 1, 40)
else:
    # canary mode: only stomp the first 8 bytes of the guard band (more may hit adjacent malloc blocks).
    m.stomp(s, length + 1, 8)
print("still alive after oob write")

# Module slot release at exit -> triggers canary check (panics in canary mode).
print("first chars", s[:3])
