class Index:
    def __init__(self) -> None:
        self.rows: dict[int, list[int]] = {}

    def replace(self, key: int) -> None:
        rows: dict[int, list[int]] = {}
        rows[key] = [key, key + 1]
        self.rows = rows


index = Index()
index.replace(4)
print(index.rows[4])
index.replace(7)
print(len(index.rows), index.rows[7])

# --- expect ---
# [4, 5]
# 1 [7, 8]
