# from os.path import join (variadic native function: list[str] assembly)
from os.path import join

def main() -> int:
    print(join("a", "b"))
    print(join("a", "b", "c"))
    return 0

main()
