# ENTRY_PEEL 快速返回块的两种极性：返回块落在真分支（jl）或假分支（jge）。
# 回归：假分支形态曾固定发 jl，-O2 把「n >= 0 时返回 n」错发成「n < 0 时返回 n」
# （-8 应得 8，实际静默输出 -8）。这里用函数值列表走间接调用，保证函数不被内联。
def absv(n: int) -> int:
    if n < 0:
        return -n
    return n

def pick(n: int) -> int:
    if n < 0:
        return n
    return n * 3

def clamp(n: int) -> int:
    if n < 5:
        return n
    return n - 1

def bump(n: int) -> int:
    if n < 5:
        return n + 1
    return n

fns = [absv, pick, clamp, bump]
vals = [-10, -5, -1, 0, 1, 4, 5, 6, 10]
for fn in fns:
    row = []
    for v in vals:
        row.append(fn(v))
    print(row)

# --- expect ---
# [10, 5, 1, 0, 1, 4, 5, 6, 10]
# [-10, -5, -1, 0, 3, 12, 15, 18, 30]
# [-10, -5, -1, 0, 1, 4, 4, 5, 9]
# [-9, -4, 0, 1, 2, 5, 5, 6, 10]
