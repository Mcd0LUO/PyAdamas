# pyadamas: strict-contract
# 0.868：全部标注齐全的导出面在契约模式下也能通过。
def add(a: int, b: int) -> int:
    return a + b

print(add(2, 3))

# --- expect ---
# 5
