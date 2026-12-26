# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def unsup(msg: str) -> None:
    raise ValueError("unsupported: " + msg)


def head_args(h: str) -> str:
    i: int = h.find("(")
    if i < 0:
        return ""
    j: int = h.rfind(")")
    if j <= i:
        return ""
    return h[i + 1:j]


def grp(n: Node, label: str) -> list[Node]:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            return n.groups[i].kids
        i += 1
    unsup("missing group " + label + " in " + n.head)
    return []


def maybe_grp(n: Node, label: str) -> list[Node]:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            return n.groups[i].kids
        i += 1
    return []


def leaf_name(n: Node) -> str:
    return head_args(n.head)


def is_float_text(txt: str) -> bool:
    if txt.find(".") >= 0:
        return True
    if txt.find("e") >= 0 or txt.find("E") >= 0:
        return True
    return False


def const_kind(txt: str) -> str:
    # Constant text from dump (float literals preserve original source text).
    if not txt:
        unsup("empty constant")
    c0: str = txt[0]
    if c0 == chr(34) or c0 == chr(39):
        return "str"
    if txt in ("True", "False"):
        return "int"
    if txt in ("None", "Ellipsis"):
        unsup("constant " + txt)
    if txt.startswith("big "):
        unsup("big int literal")
    if len(txt) >= 3 and txt[len(txt) - 3:len(txt)] == "u64":
        unsup("u64 literal")
    if txt[len(txt) - 1:len(txt)] == "j":
        unsup("complex literal")
    if is_float_text(txt):
        return "float"
    return "int"


def str_const_value(n: Node) -> str:
    # Unescape quote_str text from dump back to raw UTF-8.
    raw: str = leaf_name(n)
    if len(raw) < 2:
        unsup("bad string constant")
    q: str = raw[0]
    if q != chr(34) and q != chr(39):
        unsup("bad string constant")
    body: str = raw[1:len(raw) - 1]
    out: str = ""
    i: int = 0
    while i < len(body):
        c: str = body[i]
        if c == chr(92):
            if i + 1 >= len(body):
                unsup("bad string escape")
            d: str = body[i + 1]
            if d == chr(92):
                out += chr(92)
            elif d == chr(34):
                out += chr(34)
            elif d == chr(39):
                out += chr(39)
            elif d == "n":
                out += chr(10)
            elif d == "t":
                out += chr(9)
            else:
                unsup("unsupported string escape " + d)
            i += 2
            continue
        out += c
        i += 1
    i = 0
    while i < len(out):
        o: int = ord(out[i])
        if o < 32 and o != 9 and o != 10:
            unsup("control character in string literal")
        i += 1
    return out

