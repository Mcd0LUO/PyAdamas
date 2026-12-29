def main() -> None:
    r = range(2, 11, 3)
    print(len(r), r[0], r[-1], min(r), max(r), list(r))
    print(int(r == range(2, 11, 3)), int(r == range(2, 10, 3)))
    rr = range(10, 0, -3)
    print(min(rr), max(rr), list(rr))
    b = bytes([0, 65, 127, 255])
    print(list(b), len(bytes(4)), bytes(4) == b"\x00\x00\x00\x00")
    print(int("ell" in "hello"), int("xyz" in "hello"), int("" in "abc"))
    nums: list[int] = [10, 20, 30, 40]
    print(nums[1::2])
    try:
        bad = bytes([256])
        print(len(bad))
    except ValueError:
        print("bad_byte")


main()
