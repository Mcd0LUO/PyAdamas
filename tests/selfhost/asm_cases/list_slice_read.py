# R38 G1 值面：list[int] 切片读（pa_list_slice）+ 写回局部槽
import sys

def head(xs: list[int]) -> list[int]:
    ys: list[int] = xs[0:2]
    return ys

def main() -> int:
    a: list[int] = [5, 6, 7, 8]
    b: list[int] = head(a)
    c: list[int] = a[1:3]
    d: list[int] = a[:2]
    e: list[int] = a[2:]
    print(len(b))
    print(b[0])
    print(c[0])
    print(len(d))
    print(len(e))
    return 0

sys.exit(main())