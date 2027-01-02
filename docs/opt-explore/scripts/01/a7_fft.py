import sys
import time


def cos_series(x: float) -> float:
    x2: float = x * x
    term: float = 1.0
    s: float = 1.0
    k: int = 1
    while k <= 20:
        term = -term * x2 / float((2 * k - 1) * (2 * k))
        s += term
        k += 1
    return s


def sin_series(x: float) -> float:
    x2: float = x * x
    term: float = x
    s: float = x
    k: int = 1
    while k <= 20:
        term = -term * x2 / float((2 * k) * (2 * k + 1))
        s += term
        k += 1
    return s


def main() -> None:
    n: int = int(sys.argv[1])
    re = buffer(n)
    im = buffer(n)
    i: int = 0
    while i < n:
        re[i] = float(i % 1024) / 1024.0 - 0.5
        i += 1
    t0: float = time.perf_counter()
    j: int = 0
    i = 1
    while i < n:
        bit: int = n >> 1
        while (j & bit) != 0:
            j = j ^ bit
            bit = bit >> 1
        j = j ^ bit
        if i < j:
            tr: float = re[i]
            re[i] = re[j]
            re[j] = tr
            ti: float = im[i]
            im[i] = im[j]
            im[j] = ti
        i += 1
    length: int = 2
    while length <= n:
        ang: float = 6.283185307179586 / float(length)
        wlen_r: float = cos_series(ang)
        wlen_i: float = sin_series(ang)
        half: int = length >> 1
        i = 0
        while i < n:
            wr: float = 1.0
            wi: float = 0.0
            k: int = 0
            while k < half:
                ur: float = re[i + k]
                ui: float = im[i + k]
                vr: float = re[i + k + half] * wr - im[i + k + half] * wi
                vi: float = re[i + k + half] * wi + im[i + k + half] * wr
                re[i + k] = ur + vr
                im[i + k] = ui + vi
                re[i + k + half] = ur - vr
                im[i + k + half] = ui - vi
                nr: float = wr * wlen_r - wi * wlen_i
                wi = wr * wlen_i + wi * wlen_r
                wr = nr
                k += 1
            i += length
        length = length << 1
    ns: int = int((time.perf_counter() - t0) * 1e9)
    print("A7", ns)


main()
