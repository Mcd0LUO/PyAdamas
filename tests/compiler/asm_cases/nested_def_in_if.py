def main(flag: bool) -> int:
    if flag:
        def pick(x: int) -> int:
            return x + 10
    else:
        def pick(x: int) -> int:
            return x - 10
    return pick(4)


print(main(True), main(False))