def propagate() -> None:
    original = ValueError("left", "right")
    root = TypeError("root")
    try:
        try:
            raise original from root
        except ValueError as first:
            print(first is original, first.__cause__ is root, len(first.args))
            try:
                raise
            except ValueError as inner:
                print(inner is first, inner.__cause__ is root)
            raise first
    except ValueError as again:
        print(again is original, again.__cause__ is root, again.args[1])


class Problem(Exception):
    pass


def arguments() -> None:
    try:
        raise ValueError()
    except ValueError as zero:
        print(len(zero.args))
    try:
        raise ValueError("")
    except ValueError as one:
        print(len(one.args), one.args[0] == "")
    custom = Problem("custom")
    try:
        raise custom
    except Problem as caught:
        print(caught is custom, caught.args[0])
    try:
        raise custom
    except Exception as caught2:
        print(caught2 is custom)


def ordering() -> None:
    out = []
    try:
        out.append(1)
        raise KeyError("k")
    except KeyError:
        out.append(2)
    else:
        out.append(3)
    finally:
        out.append(4)
    print(out)


propagate()
arguments()
ordering()
