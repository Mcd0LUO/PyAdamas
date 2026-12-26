# from_bytes/fromhex on type names.
def main() -> int:
    v1: bytes = b"\x01\x00"
    v2: bytes = b"\x00\x02"
    print(int.from_bytes(v1, "little"))
    print(int.from_bytes(v2, "big"))
    print(float.fromhex("0x1.8p+1"))
    print(bytes.fromhex("41 42"))
    print(len(bytes.fromhex("4142")))
    return 0

main()
