# 0.641: boundaries of match literal patterns (bare star / bytes / negative Big / complex)
match b"ab":
    case b"ab":
        print("bytes ok")
    case _:
        print("bytes no")

match -100000000000000000000:
    case -100000000000000000000:
        print("negbig ok")
    case _:
        print("negbig no")

match 1 + 2j:
    case 1 + 2j:
        print("complex ok")
    case _:
        print("complex no")

match 1 - 2j:
    case 1 + 2j:
        print("complex wrong")
    case 1 - 2j:
        print("complex minus ok")
    case _:
        print("complex minus no")

# --- expect ---
# bytes ok
# negbig ok
# complex ok
# complex minus ok
