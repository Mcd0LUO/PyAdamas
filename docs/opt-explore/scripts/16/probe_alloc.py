# Partition 16 probe: allocation/RC/GC pressure at small scale.
# Usage: probe.exe churn <n> | nodes <n>
# Timed region mirrors ultra-bench C3 (long-lived typed instances) and
# B/H-style short-lived str+dict+list churn. Sink checksums prevent elision.
import sys
import time


class Node:
    a: int
    b: int
    c: int

    def __init__(self, a: int, b: int, c: int) -> None:
        self.a = a
        self.b = b
        self.c = c


def run_churn(n: int) -> int:
    ring: list[dict[str, int]] = []
    i: int = 0
    check: int = 0
    t0: float = time.perf_counter()
    while i < n:
        s: str = str(i)
        d: dict[str, int] = {"a": i, "b": i * 3 + 1}
        parts: list[str] = [s, str(i + 1)]
        # Keep a bounded live ring; overwrite releases the previous dict/str.
        if len(ring) < 8:
            ring.append(d)
        else:
            ring[i % 8] = d
        check += len(parts[0]) + len(parts[1]) + len(d)
        check += d["a"] + d["b"]
        i += 1
    ms: float = (time.perf_counter() - t0) * 1000.0
    print("RESULT churn n=" + str(n) + " ms=" + str(ms) + " check=" + str(check))
    return check


def run_nodes(n: int) -> int:
    nodes: list[Node] = []
    i: int = 0
    t0: float = time.perf_counter()
    while i < n:
        nodes.append(Node(i, i * 3 + 1, i * 7 + 2))
        i += 1
    s: int = 0
    for p in nodes:
        s = s + p.a ^ p.b ^ p.c
    ms: float = (time.perf_counter() - t0) * 1000.0
    print("RESULT nodes n=" + str(n) + " ms=" + str(ms) + " check=" + str(s))
    return s


def main() -> None:
    case: str = sys.argv[1]
    n: int = int(sys.argv[2])
    if case == "churn":
        run_churn(n)
    else:
        run_nodes(n)


main()
