# R56 covunk：round(int, n)（pa_round_i64）与 round(big, n)（pa_big_round）。
print(round(15, -1), round(25, -1), round(5, -1))
print(round(7))
b: big = 123456789012345678901234567890
print(round(b, -3))
print(round(b, 0), round(b, 7))
