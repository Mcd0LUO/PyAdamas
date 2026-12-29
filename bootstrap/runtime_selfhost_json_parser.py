import json


def main() -> None:
    xs: list[int] = json.loads(" [ 1 , -2 , 0 , 9223372036854775807 , -9223372036854775808 ] ")
    print(xs)
    f0: float = json.loads("-1.5")
    f1: float = json.loads("2.25e2")
    f2: float = json.loads("1e-3")
    print(f0, f1, f2)
    s: str = json.loads('  "hello \\"\\n\\t\\/\\\\ \\u00e9 \\u4e2d \\ud83d\\ude42"  ')
    print(s)
    d: dict[str, int] = json.loads('{"a": 1, "b\\nc": 2}')
    print(d["a"], d["b\nc"])
    bt: bool = json.loads("true")
    bf: bool = json.loads("false")
    print(bt, bf)
    try:
        bad: list[int] = json.loads("[1, ]")
        print(len(bad))
    except ValueError as e:
        print("trail", len(str(e)) > 0)
    try:
        bad2: str = json.loads('"\\u123g"')
        print(bad2)
    except ValueError as e:
        print("hex", len(str(e)) > 0)
    try:
        bad3: str = json.loads('"\\ud83d"')
        print(bad3)
    except ValueError as e:
        print("surr", len(str(e)) > 0)


main()
