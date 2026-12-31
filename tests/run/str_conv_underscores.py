# int()/float() underscore validation matches CPython, including prefix and float forms.
for s in ("1_000", "+1_2_3", "1_0_5", "0x_ff", "0b_10_1", "0o_7_7"):
    print("int", s, int(s, 0))
for s in ("1_", "_1", "1__2", "0x_", "0x__ff"):
    try:
        int(s, 0)
        print("intbad", s, "ok")
    except ValueError as e:
        print("intbad", s, str(e))

for s in ("1_000.25", "1e1_0", "  1_2.3_4  "):
    print("float", repr(s), repr(float(s)))
for s in ("_1", "1_", "1__2", "1_.2", "1._2", "1e_2", "1_e2"):
    try:
        float(s)
        print("floatbad", s, "ok")
    except ValueError as e:
        print("floatbad", s, str(e))
# --- expect ---
# int 1_000 1000
# int +1_2_3 123
# int 1_0_5 105
# int 0x_ff 255
# int 0b_10_1 5
# int 0o_7_7 63
# intbad 1_ invalid literal for int() with base 0: '1_'
# intbad _1 invalid literal for int() with base 0: '_1'
# intbad 1__2 invalid literal for int() with base 0: '1__2'
# intbad 0x_ invalid literal for int() with base 0: '0x_'
# intbad 0x__ff invalid literal for int() with base 0: '0x__ff'
# float '1_000.25' 1000.25
# float '1e1_0' 10000000000.0
# float '  1_2.3_4  ' 12.34
# floatbad _1 could not convert string to float: '_1'
# floatbad 1_ could not convert string to float: '1_'
# floatbad 1__2 could not convert string to float: '1__2'
# floatbad 1_.2 could not convert string to float: '1_.2'
# floatbad 1._2 could not convert string to float: '1._2'
# floatbad 1e_2 could not convert string to float: '1e_2'
# floatbad 1_e2 could not convert string to float: '1_e2'
