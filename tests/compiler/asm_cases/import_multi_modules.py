# multiple modules in one import statement (zero IR instructions, each alias registered)
import math, os

def main() -> int:
    print(os.getpid() > 0)
    print(math.floor(2.9))
    return 0

main()
