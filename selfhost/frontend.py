# selfhost/frontend.py —— pa 前端入口：词法/语法（parser.py）+ 脱糖（desugar.py）+ dump
# 输出与 stage0 `pyadamas ast`（parser.parse → desugar_lambdas → dump）逐字节对齐。
import sys
from parser import Node, parse_source, read_source, emit_module
import desugar

def run_main() -> int:
    args: list[str] = sys.argv
    if len(args) < 2:
        return 2
    src: str = read_source(args[1])
    mod: Node = parse_source(src)
    desugar.desugar_module(mod)
    emit_module(mod)
    return 0

def main() -> int:
    try:
        return run_main()
    except ValueError as e:
        sys.stderr.write(str(e) + chr(10))
        return 2
    except IndexError as e2:
        sys.stderr.write(str(e2) + chr(10))
        return 2

sys.exit(main())