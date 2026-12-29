def main() -> None:
    print(int(range(2, 11, 3) == range(2, 10, 3)))
    print(int(range(0, 0, 1) == range(5, 2, 3)))
    print(int(range(5, 6, 1) == range(5, 100, 200)))
    print(int(range(2, 11, 3) == range(2, 10, 2)))
    print(int(range(10, 0, -3) == range(10, -1, -3)))


main()

# --- expect ---
# 1
# 1
# 1
# 0
# 1
