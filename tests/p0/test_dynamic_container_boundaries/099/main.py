def f() -> dict[str, int]:
    return {"x": "bad"}
print(f()["x"])
