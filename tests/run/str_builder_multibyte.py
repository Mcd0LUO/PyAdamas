# str builder (list to byte buffer + "".join) multibyte element regression:
# fast path handles single-byte elements only; multibyte elements use pa_sb_append2 (SB_PUBDELTA:
# pub tracks code-point minus byte delta, finalizes with bytes+delta to restore code point count). Covers: pure multibyte,
# mixed, empty table, single element, consecutive multibyte, and cumulative consistency as length changes.

def build_mixed(n: int) -> str:
    parts = []
    for i in range(n):
        m = i % 4
        if m == 0:
            parts.append("漢")      # 3 bytes / 1 codepoint
        elif m == 1:
            parts.append("é")      # 2 bytes / 1 code point
        elif m == 2:
            parts.append("a")      # 1 byte / 1 code point
        else:
            parts.append("🙂")      # 4 bytes / 1 code point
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
