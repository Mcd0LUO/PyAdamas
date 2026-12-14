# R38：堆形参被函数体写过 → 入口 retain / 出口 release（finalize_param_borrows 只删只读）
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