def wide(n: int) -> int:
    a0: int = n
    a1: int = a0 + 1
    a2: int = a1 + a0
    a3: int = a2 + a1
    a4: int = a3 + a2
    a5: int = a4 + a3
    a6: int = a5 + a4
    a7: int = a6 + a5
    a8: int = a7 + a6
    a9: int = a8 + a7
    a10: int = a9 + a8
    a11: int = a10 + a9
    a12: int = a11 + a10
    a13: int = a12 + a11
    a14: int = a13 + a12
    a15: int = a14 + a13
    a16: int = a15 + a14
    a17: int = a16 + a15
    a18: int = a17 + a16
    a19: int = a18 + a17
    a20: int = a19 + a18
    a21: int = a20 + a19
    a22: int = a21 + a20
    a23: int = a22 + a21
    a24: int = a23 + a22
    a25: int = a24 + a23
    a26: int = a25 + a24
    a27: int = a26 + a25
    a28: int = a27 + a26
    a29: int = a28 + a27
    a30: int = a29 + a28
    a31: int = a30 + a29
    a32: int = a31 + a30
    a33: int = a32 + a31
    a34: int = a33 + a32
    a35: int = a34 + a33
    a36: int = a35 + a34
    a37: int = a36 + a35
    a38: int = a37 + a36
    a39: int = a38 + a37
    i: int = 0
    total: int = 0
    while i < 3:
        total = total + a0 + a1 + a2 + a3 + a4 + a5 + a6 + a7 + a8 + a9
        total = total + a10 + a11 + a12 + a13 + a14 + a15 + a16 + a17
        total = total + a18 + a19 + a20 + a21 + a22 + a23 + a24 + a25
        total = total + a26 + a27 + a28 + a29 + a30 + a31 + a32 + a33
        total = total + a34 + a35 + a36 + a37 + a38 + a39
        i += 1
    return total

def main() -> int:
    print(wide(2))
    return 0

main()
