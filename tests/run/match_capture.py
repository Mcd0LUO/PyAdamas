# match capture commits only after the whole pattern (including guard) succeeds; duplicate capture compares by type

x = "orig"
v = ["a", 1]
match v:
    case [x, 2]:
        print("hit")
    case _:
        print("miss")
print("x =", x)

# Guard failure also does not commit
y = "keep"
match ["q", 9]:
    case [y, n] if n > 100:
        print("guarded hit")
    case _:
        print("guarded miss")
print("y =", y)

# Success path must commit
z = "before"
match ["w", 3]:
    case [z, n]:
        print("ok", z, n)
print("z =", z)

# Duplicate capture: equal content but different objects
s1 = "ab"
s2 = "a" + "b"
match [s1, s2]:
    case [d, d]:
        print("dup matched")
    case _:
        print("dup miss")

# --- expect ---
# miss
# x = orig
# guarded miss
# y = keep
# ok w 3
# z = w
# dup matched
