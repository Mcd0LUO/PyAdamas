from collections import deque


def main() -> None:
    d = deque([1, 2, 3, 2, 4])
    print(len(d), d[0], d[-1], d.count(2), d.index(2))
    d.extend([5, 6])
    d.extendleft([0])
    print(d.popleft(), d.pop(), len(d))
    d.clear()
    print(len(d))
    dm = deque([10, 20, 30], maxlen=2)
    print(len(dm), dm.maxlen, dm[0], dm[1])


main()
