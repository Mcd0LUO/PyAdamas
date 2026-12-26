# heap parameter written by body -> retain at entry / release at exit (finalize_param_borrows drops read-only only)
import sys

def trunc(detail: str) -> str:
    nz: int = 3
    if nz >= 0:
        detail = detail[0:nz]
    return detail

def main() -> int:
    print(trunc("abcdef"))
    return 0

sys.exit(main())