# from os import constants (str constant global init + RC)
from os import sep, linesep

def main() -> int:
    print(sep)
    print(len(linesep) >= 1)
    print(linesep == chr(10))
    return 0

main()
