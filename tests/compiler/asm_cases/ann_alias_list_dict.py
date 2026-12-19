def get(m: List[Dict[str, int]]) -> int:
    return m[0]["k"]

print(get([{"k": 6}]))
