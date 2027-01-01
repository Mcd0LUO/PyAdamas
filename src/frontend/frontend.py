# Frontend entry: lex/parse (parser.py) + desugar (desugar.py) + AST dump.
import sys
from parser import Node, parse_source, read_source, dump_module
import desugar

def run_main() -> int:
    args: list[str] = sys.argv
    if len(args) < 2:
        return 2
    src: str = read_source(args[1])
    mod: Node = parse_source(src)
    desugar.desugar_module(mod)
    dump_module(mod)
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
    except RecursionError:
        sys.stderr.write("maximum nesting depth exceeded" + chr(10))
        return 2

sys.exit(main())