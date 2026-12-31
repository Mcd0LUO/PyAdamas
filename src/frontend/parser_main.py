# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).



# AST dump formatter.

def dump_node(n: Node, ind: int, out: list[str]) -> None:
    k: str = n.kind
    if k == 'LEAF':
        out.append(pad(ind) + n.head)
        return
    if k == 'SEQ':
        out.append(pad(ind) + n.head)
        for c in n.kids:
            dump_node(c, ind + 1, out)
        return
    if k == 'BIN':
        out.append(pad(ind) + n.head)
        for c in n.kids:
            dump_node(c, ind + 1, out)
        return
    if k in ('LABELED', 'CALL'):
        out.append(pad(ind) + n.head)
        for g in n.groups:
            out.append(pad(ind + 1) + g.label)
            for c in g.kids:
                dump_node(c, ind + 2, out)
        return
    if k == 'CMP':
        out.append(pad(ind) + n.head)
        dump_node(n.kids[0], ind + 1, out)
        i: int = 1
        while i < len(n.kids):
            out.append(pad(ind + 1) + 'op: ' + n.labels[i - 1])
            dump_node(n.kids[i], ind + 1, out)
            i += 1
        return
    if k == 'LC':
        out.append(pad(ind) + n.head)
        for g in n.groups:
            out.append(pad(ind + 1) + g.label)
            for c in g.kids:
                dump_node(c, ind + 2, out)
        for c in n.kids:
            dump_node(c, ind + 1, out)
        return
    if k == 'SCGE':
        out.append(pad(ind) + n.head)
        for c in n.kids:
            dump_node(c, ind + 1, out)
        return
    if k == 'DCMP':
        out.append(pad(ind) + n.head)
        for g in n.groups:
            out.append(pad(ind + 1) + g.label)
            for c in g.kids:
                dump_node(c, ind + 2, out)
        for c in n.kids:
            dump_node(c, ind + 1, out)
        return
    if k in ('IF', 'WHILE', 'FOR', 'TRY', 'STRUCTDEF', 'FMT'):
        out.append(pad(ind) + n.head)
        for g in n.groups:
            out.append(pad(ind + 1) + g.label)
            for c in g.kids:
                dump_node(c, ind + 2, out)
        return
    if k == 'FUNCDEF':
        out.append(pad(ind) + n.head)
        gi: int = 0
        while gi < len(n.groups) and n.groups[gi].label == 'decorator:':
            out.append(pad(ind + 1) + 'decorator:')
            for c in n.groups[gi].kids:
                dump_node(c, ind + 2, out)
            gi += 1
        out.append(pad(ind + 1) + 'params:' + n.params)
        while gi < len(n.groups):
            g: Group = n.groups[gi]
            out.append(pad(ind + 1) + g.label)
            for c in g.kids:
                dump_node(c, ind + 2, out)
            gi += 1
        return
    if k == 'CLASSDEF':
        out.append(pad(ind) + n.head)
        for c in n.kids:
            dump_node(c, ind + 1, out)
        for g in n.groups:
            out.append(pad(ind + 1) + g.label)
            for c in g.kids:
                dump_node(c, ind + 2, out)
        return
    if k == 'WITH':
        out.append(pad(ind) + n.head)
        for c in n.kids:
            dump_node(c, ind + 1, out)
        for g in n.groups:
            for c in g.kids:
                dump_node(c, ind + 2, out)
        return
    if k == 'MATCH':
        out.append(pad(ind) + n.head)
        dump_node(n.kids[0], ind + 1, out)
        i2: int = 0
        while i2 < len(n.groups):
            out.append(pad(ind + 1) + 'case guard=' + n.labels[i2])
            for c in n.groups[i2].kids:
                dump_node(c, ind + 2, out)
            i2 += 1
        return
    if k == 'LAMBDA':
        out.append(pad(ind) + n.head)
        out.append(pad(ind + 1) + 'params:' + n.params)
        for c in n.kids:
            dump_node(c, ind + 1, out)
        return
    if k == 'COMPREH':
        out.append(pad(ind) + n.head)
        for g in n.groups:
            out.append(pad(ind + 1) + g.label)
            for c in g.kids:
                dump_node(c, ind + 2, out)
        return
    raise ValueError('unknown node kind ' + k)

def encode_out(text: str) -> str:
    pieces: list[str] = []
    for c in text:
        o: int = ord(c)
        if o >= 57472 and o <= 57599:
            pieces.append(chr(o - 57344))
        elif o < 128:
            pieces.append(c)
        else:
            for b in c.encode():
                pieces.append(chr(b))
    return ''.join(pieces)

def parse_source(src: str, canonical: int = 0) -> Node:
    toks: list[Tok] = Lexer(src).run()
    if canonical == 0:
        return Parser(toks).parse()
    parser: Parser = Parser(toks)
    parser.canonical_parse = canonical
    return parser.parse()

def read_source(path: str) -> str:
    f = open(path, 'r')
    src: str = f.read()
    f.close()
    if len(src) > 0 and ord(src[0]) == 65279:
        src = src[1:]
    if src.find(chr(13)) >= 0:
        pieces: list[str] = []
        i: int = 0
        while i < len(src):
            c: str = src[i]
            if ord(c) == 13:
                pieces.append(chr(10))
                if i + 1 < len(src) and ord(src[i + 1]) == 10:
                    i += 1
            else:
                pieces.append(c)
            i += 1
        src = ''.join(pieces)
    return src

def dump_module(mod: Node) -> None:
    out: list[str] = []
    dump_node(mod, 0, out)
    buf: list[str] = []
    for line in out:
        buf.append(line)
        buf.append(chr(10))
    fo = open('/dev/stdout', 'w', encoding='latin-1')
    fo.write(encode_out(''.join(buf)))
    fo.close()

def run_main() -> int:
    args: list[str] = sys.argv
    if len(args) < 2:
        return 2
    mod: Node = parse_source(read_source(args[1]))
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
        sys.stderr.write('maximum nesting depth exceeded' + chr(10))
        return 2

if __name__ == '__main__':
    sys.exit(main())
