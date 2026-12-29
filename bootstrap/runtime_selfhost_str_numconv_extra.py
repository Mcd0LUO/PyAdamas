def show_none(x: object) -> None:
    print(str(x))


def main() -> None:
    print(str(True), str(False))
    show_none(None)
    print((0.0).hex(), (-0.0).hex(), (1.5).hex(), (-2.25).hex())
    print(round(2.5), round(3.5), round(1.2345, 2),
          round(1250.0, -2), round(1350.0, -2), round(-1250.0, -2))


main()
