# str builder（list 转字节缓冲 + "".join）的多字节元素回归：
# 快路径只处理「单字节元素」，多字节元素走 pa_sb_append2（R35 SB_PUBDELTA：
# pub 按「码点-字节差」记账，收尾用 字节数+差 还原码点数）。覆盖：纯多字节、
# 混合、空表、单元素、连续多字节、以及长度逐个变化时的累计一致性。

def build_mixed(n: int) -> str:
    parts = []
    for i in range(n):
        m = i % 4
        if m == 0:
            parts.append("漢")      # 3 字节 / 1 码点
        elif m == 1:
            parts.append("é")      # 2 字节 / 1 码点
        elif m == 2:
            parts.append("a")      # 1 字节 / 1 码点
        else:
            parts.append("🙂")      # 4 字节 / 1 码点
    return "".join(parts)

def build_ascii(n: int) -> str:
    parts = []
    for i in range(n):
        parts.append(str(i % 10))
    return "".join(parts)

total = 0
for k in range(0, 13):
    s = build_mixed(k)
    total += len(s)
    print(k, len(s), s)

print(len(build_ascii(25)))
print(build_ascii(25))
print(len("".join([])))
print(len("".join(["漢"])))
print(len("".join(["漢", "a", "é", "🙂", "", "bb"])))
print(total)

# --- expect ---
# 0 0 
# 1 1 漢
# 2 2 漢é
# 3 3 漢éa
# 4 4 漢éa🙂
# 5 5 漢éa🙂漢
# 6 6 漢éa🙂漢é
# 7 7 漢éa🙂漢éa
# 8 8 漢éa🙂漢éa🙂
# 9 9 漢éa🙂漢éa🙂漢
# 10 10 漢éa🙂漢éa🙂漢é
# 11 11 漢éa🙂漢éa🙂漢éa
# 12 12 漢éa🙂漢éa🙂漢éa🙂
# 25
# 0123456789012345678901234
# 0
# 1
# 6
# 78
