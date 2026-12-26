import os
d: dict[str, str] = {"A": "1"}
os.environ.update(**d)
