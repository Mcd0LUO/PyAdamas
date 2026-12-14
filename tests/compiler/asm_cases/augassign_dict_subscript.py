import sys
def main() -> int:
    d: dict[str, int] = {}
    d['a'] = 1
    d['b'] = 2
    d['a'] += 10
    d['b'] += 20
    print(d['a'])
    print(d['b'])
    return 0
sys.exit(main())
