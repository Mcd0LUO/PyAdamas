d: dict[str, int] = {"k": 7}
a: dict[str, str] = {"k": "bad"}
obj: dict[str, object] = {"k": 1.5}
d.update(obj)
