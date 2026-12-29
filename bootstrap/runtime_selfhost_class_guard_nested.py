class Box:
    def __init__(self, v: int) -> None:
        self.v = v


def check_matrix(x: object) -> int:
    m: list[list[int]] = x
    return m[0][1] + m[1][0]


def check_map(x: object) -> int:
    d: dict[str, list[int]] = x
    return len(d["a"]) + d["b"][0]


def check_nested_dict(x: object) -> int:
    d: dict[str, dict[str, int]] = x
    return d["k"]["v"]


def check_boxes(x: object) -> int:
    bs: list[list[Box]] = x
    return bs[0][0].v + bs[1][0].v


def check_str_matrix(x: object) -> str:
    ms: list[list[str]] = x
    return ms[0][0] + "-" + ms[1][0]


def main() -> None:
    print(check_matrix([[1, 2], [3, 4]]))
    print(check_map({"a": [10, 20], "b": [30]}))
    print(check_nested_dict({"k": {"v": 99}}))
    print(check_boxes([[Box(7)], [Box(11)]]))
    print(check_str_matrix([["hi"], ["there"]]))


main()
