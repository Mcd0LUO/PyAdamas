# type(x) result and type name used as a value (type object) equality comparison.
def main() -> int:
    print(type(5) == int, type("s") == int)
    print(type(5) == int, type(2.5) == float)
    print(type(True) == bool, type(b"z") == bytes)
    print(type(5) != str, type(5) != int)
    return 0

main()
