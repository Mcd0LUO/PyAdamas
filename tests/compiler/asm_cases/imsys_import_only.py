# import sys emits no IR (only statement-level rc_mark hole); sys.argv borrows the global list.
import sys

def main() -> int:
    return len(sys.argv) - 1

print(main())
