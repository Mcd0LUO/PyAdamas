from collections import deque


def main() -> None:
    d: deque[int] = deque()
    for i in range(20):
        if i % 2 == 0:
            d.append(i)
        else:
            d.appendleft(i)
    print(len(d), d[0], d[-1])
    d.rotate(3)
    print(list(d))
    d.rotate(-7)
    print(list(d))
    d.rotate(0)
    d.rotate(40)
    print(list(d))
    d.reverse()
    print(list(d))
    d.insert(0, 99)
    d.insert(5, 88)
    d.insert(999, 77)
    print(list(d))
    d.remove(88)
    d.remove(99)
    print(list(d))
    c = d.copy()
    c.append(123)
    print(len(d), len(c))
    b: deque[int] = deque([1, 2, 3, 4], maxlen=4)
    b.append(5)
    b.appendleft(0)
    print(list(b))
    b.rotate(1)
    print(list(b))
    b.rotate(-2)
    print(list(b))


main()
