# dict[unknown, unknown] parameter/local (bare dict annotation, unannotated empty dict).
def count(m: dict) -> int:
    return len(m)

def local_empty() -> int:
    d = {}
    return len(d)

d = {}
print(count(d), local_empty(), len(d))
