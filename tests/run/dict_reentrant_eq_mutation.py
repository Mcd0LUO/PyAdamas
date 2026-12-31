# A custom __eq__ that mutates the dict during lookup must not corrupt the probe.
class Trigger:
    def __init__(self, tag: str, d, done: bool = False) -> None:
        self.tag = tag
        self.d = d
        self.done = done

    def __hash__(self) -> int:
        return 7

    def __eq__(self, other: object) -> bool:
        if not self.done:
            self.done = True
            add_keys()
        return self.tag == other.tag


d = {}
k1 = Trigger("a", d)
k2 = Trigger("b", d)


def add_keys() -> None:
    for j in range(40):
        d[Trigger("k" + str(j), d, True)] = j


d[k1] = 1
print(d.get(k2, "none"))
print(d.get(Trigger("a", d, True)))
print(len(d))

# --- expect ---
# none
# 1
# 41
