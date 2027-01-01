# to_bytes keyword arguments evaluate in source order (signed before length).
log: list[str] = []


def mk(tag: str, v: int) -> int:
    log.append(tag)
    return v


def mkbool(tag: str, b: bool) -> bool:
    log.append(tag)
    return b


print((7).to_bytes(signed=mkbool("signed", True), length=mk("length", 2)))
print(log)
log = []
print((7).to_bytes(length=mk("length", 2), signed=mkbool("signed", True)))
print(log)
log = []
print((7).to_bytes(mk("length", 2), "big", signed=mkbool("signed", True)))
print(log)
log = []
print((5).to_bytes(length=mk("length", 1)))
print(log)

# --- expect ---
# b'\x00\x07'
# ['signed', 'length']
# b'\x00\x07'
# ['length', 'signed']
# b'\x00\x07'
# ['length', 'signed']
# b'\x05'
# ['length']
