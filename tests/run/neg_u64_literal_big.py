def main() -> None:
    imin: object = -9223372036854775807 - 1
    imax: object = 9223372036854775807
    below: object = -9223372036854775809
    neg_umax: object = -18446744073709551615
    above: big = 9223372036854775808
    print(imin, imax, below, neg_umax, above)
    print(imax == below, below < imin, neg_umax < below, above > imax)
    print(type(below).__name__, type(neg_umax).__name__)
    bd: dict[object, str] = {
        imin: "min",
        imax: "max",
        below: "below",
        neg_umax: "neg_umax",
    }
    print(len(bd))
    print(bd[imin], bd[imax], bd[below], bd[neg_umax])
    print(bd[-9223372036854775808], bd[9223372036854775807],
          bd[-9223372036854775809], bd[-18446744073709551615])


main()

# --- expect ---
# -9223372036854775808 9223372036854775807 -9223372036854775809 -18446744073709551615 9223372036854775808
# False True True True
# int int
# 4
# min max below neg_umax
# min max below neg_umax
