# Subscripting unknown: must not silently decode with machine semantics (historical stdlib second-round optimization record section 7.3).
#
# Values statically typed unknown now dispatch by **actual runtime kind**: list/tuple take an element,
# dict takes a value, str takes a codepoint. It used to always emit IndexLoad (dereferencing 8 bytes as a PyAdamasList
# pointer): an unknown dict gave a fake 'list index out of range' and unknown str / small integers segfaulted directly (measured in 0.495).
# unknown str / small integers segfaulted directly (measured in 0.495).
#
# The reproduction path does not depend on tarfile: queue.Queue's element type is unknown (list[unknown]) and
# get_nowait() returns unknown -- the same lowering path as a native function returning unknown.
import queue


def fetch(q: queue.Queue) -> unknown:
    return q.get_nowait()


q = queue.Queue()

# tuple (elements are heap objects) / list / scalar tuple (not in the RC index) / dict / str
q.put((1, "one"))
v = fetch(q)
print(v[0], v[1], v[-1])

q.put([10, 20, 30])
w = fetch(q)
print(w[1], w[-2])

q.put((7, 8))
t = fetch(q)
print(t[0], t[1])

q.put({"k": 7})
d = fetch(q)
print(d["k"])

q.put("abcd")
s = fetch(q)
print(s[1], s[-2])

# Non-container: small integers can be safely ruled out (malloc never returns addresses below 64KB), raise TypeError.
q.put(99)
n = fetch(q)
try:
    print(n[0])
except TypeError as e:
    print(type(e).__name__)

# None likewise (in the dynamic domain None is the canonical singleton box).
q.put(None)
m = fetch(q)
try:
    print(m[0])
except TypeError as e:
    print(type(e).__name__)

# Out of range still raises IndexError by the container contract (not TypeError).
q.put([5])
o = fetch(q)
try:
    print(o[3])
except IndexError as e:
    print(type(e).__name__)

# --- expect ---
# 1 one one
# 20 20
# 7 8
# 7
# b c
# TypeError
# TypeError
# IndexError
