# Assigning a factory/method return value to a local variable must keep the class method surface.
#
# Verified: chained calls and "assign to local first" share the same typecheck + lowering
# path, same static type; this test pins that -- if local variable types ever degrade to unknown,
# the old symptom "method surface only works on chains/globals" turns red here first.


class Reader:
    def __init__(self, data: str) -> None:
        self.data: str = data

    def read(self) -> str:
        return self.data

    def size(self) -> int:
        return len(self.data)


class Archive:
    def __init__(self, data: str) -> None:
        self.data: str = data

    def open_member(self, name: str) -> Reader:
        return Reader(self.data + ":" + name)

    def peek(self, name: str) -> Reader:
        # No return annotation: return type inferred from body, call site still gets class method surface.
        return self.open_member(name)


def dump(a: Archive) -> None:
    r = a.open_member("a.txt")            # captured in local variable
    print(r.read(), r.size())
    print(a.open_member("b.txt").read())  # chained
    p = a.peek("c.txt")                   # inferred return type
    print(p.read())
    pool: list[Reader] = [a.open_member("d.txt")]
    q = pool[0]                           # captured from container element
    print(q.read())


a: Archive = Archive("zip")
dump(a)

# --- expect ---
# zip:a.txt 9
# zip:b.txt
# zip:c.txt
# zip:d.txt
