def main() -> int:
    n: int = 16
    total: int = n * n
    a = buffer(total)
    b = buffer(total)
    c = buffer(total)
    i: int = 0
    while i < total:
        a[i] = float(i)
        b[i] = float(i % 7)
        i += 1
    i = 0
    while i < n:
        row_i: int = i * n
        k: int = 0
        while k < n:
            aik: float = a[row_i + k]
            row_k: int = k * n
            j: int = 0
            while j < n:
                c[row_i + j] = c[row_i + j] + aik * b[row_k + j]
                j += 1
            k += 1
        i += 1
    s: float = 0.0
    p: int = 0
    while p < total:
        s = s + c[p]
        p += 1
    print(s)
    return 0

main()
