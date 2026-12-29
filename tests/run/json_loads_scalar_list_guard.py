import json


def roundtrip_float(xs: list[float]) -> list[float]:
    u: object = xs
    out: list[float] = u
    return out


def main() -> None:
    fs: list[float] = json.loads("[0, -1.5, 2.25e2, 1e-3]", [0.0])
    fs2: list[float] = roundtrip_float(fs)
    print(fs2)
    bs: list[bool] = json.loads("[true, false]", [False])
    print(bs)
    xs: list[int] = json.loads("[1, 2, 3]")
    print(xs)


main()

# --- expect ---
# [0.0, -1.5, 225.0, 0.001]
# [True, False]
# [1, 2, 3]
