# import sys constant members (const.int/const.str folding)
import sys

def main() -> int:
    print(sys.maxsize > 0)
    print(sys.platform)
    print(sys.byteorder)
    return 0

main()
