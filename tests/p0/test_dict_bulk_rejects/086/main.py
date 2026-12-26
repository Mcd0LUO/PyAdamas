d: dict[str, int] = {"k": 7}
a: dict[str, str] = {"k": "bad"}
s: dict[str, list[int]] = {"k": [1]}
t: dict[str, list[object]] = {}
t.update(s)
