# Both lexer modules supply their own cursor and suffix policy. Advancing
# before validation preserves the diagnostic cursor even on malformed input.
def number_digits(lx: Lexer, base: int) -> None:
    while not lx.at_end():
        ch: str = lx.peek_at(0)
        if ch != '_' and not number_is_base_digit(ch, base):
            break
        lx.advance()

def number_scan(lx: Lexer, display: bool) -> tuple[int, str, bool, bool]:
    start: int = lx.pos
    base: int = number_base_of(lx.peek_at(0), lx.peek_at(1))
    floating: bool = False
    imaginary: bool = False
    if base != 0:
        lx.advance()
        lx.advance()
        number_digits(lx, base)
    else:
        base = 10
        number_digits(lx, base)
        if lx.peek_at(0) == '.':
            floating = True
            lx.advance()
            number_digits(lx, base)
        if lx.peek_at(0) in ('e', 'E'):
            floating = True
            lx.advance()
            if lx.peek_at(0) in ('+', '-'):
                lx.advance()
            if not number_is_base_digit(lx.peek_at(0), 10):
                raise ValueError('invalid exponent in number literal')
            number_digits(lx, base)
        if lx.peek_at(0) in ('j', 'J'):
            imaginary = True
            lx.advance()
    raw: str = lx.sub(start, lx.pos)
    clean: str = number_strip_underscores(raw)
    if base != 10:
        clean = clean[2:]
        if not clean:
            raise ValueError('invalid number literal')
    if not number_valid_underscores(raw, base):
        raise ValueError('invalid underscore in number literal')
    suffix: str = lx.peek_at(0)
    if lx.is_ident_char(suffix) and (not display or (suffix != "_" and ord(suffix) < 128)):
        if base != 10:
            raise ValueError('invalid digit in base literal')
        if display:
            raise ValueError('invalid decimal literal')
        raise ValueError('invalid number literal')
    if base == 10 and not floating and not imaginary and number_bad_leading_zero(clean):
        raise ValueError('leading zeros in decimal integer literals are not permitted')
    return (base, clean, floating, imaginary)

def number_digit_value(c: str) -> int:
    if len(c) != 1:
        return -1
    o: int = ord(c)
    if o >= 48 and o <= 57:
        return o - 48
    if o >= 97 and o <= 102:
        return o - 97 + 10
    if o >= 65 and o <= 70:
        return o - 65 + 10
    return -1

def number_is_base_digit(c: str, base: int) -> bool:
    dv: int = number_digit_value(c)
    return dv >= 0 and dv < base

def number_valid_underscores(text: str, base: int) -> bool:
    n: int = len(text)
    i: int = 0
    while i < n:
        if text[i] != '_':
            i += 1
            continue
        if i == 0 or i + 1 >= n:
            return False
        prev: str = text[i - 1]
        nxt: str = text[i + 1]
        if not number_is_base_digit(nxt, base):
            return False
        if number_is_base_digit(prev, base):
            i += 1
            continue
        if base != 10 and i == 2 and text[0] == '0':
            if prev == 'x' or prev == 'X' or prev == 'o' or prev == 'O' or prev == 'b' or prev == 'B':
                i += 1
                continue
        return False
    return True

def number_base_of(c0: str, c1: str) -> int:
    if c0 != '0' or len(c1) != 1:
        return 0
    if c1 == 'x' or c1 == 'X':
        return 16
    if c1 == 'o' or c1 == 'O':
        return 8
    if c1 == 'b' or c1 == 'B':
        return 2
    return 0

def number_strip_underscores(text: str) -> str:
    out: str = ''
    for ch in text:
        if ch != '_':
            out += ch
    return out

def number_bad_leading_zero(clean: str) -> bool:
    if len(clean) <= 1 or clean[0] != '0':
        return False
    for ch in clean:
        if ch != '0':
            return True
    return False

def number_int_digits(clean: str) -> str:
    k: int = 0
    while k < len(clean) and clean[k] == '0':
        k += 1
    return clean[k:]

def number_int_kind(digits: str) -> int:
    # 0 = INT, 1 = INTU64, 2 = INTBIG; digits has no leading zeros.
    if len(digits) > 20:
        return 2
    if len(digits) == 20:
        if digits > '18446744073709551615':
            return 2
        return 1
    if len(digits) == 19 and digits > '9223372036854775807':
        return 1
    return 0

def number_base_value(clean: str, base: int) -> int:
    val: int = 0
    for dg in clean:
        val = val * base + number_digit_value(dg)
    return val

def number_base_to_decimal(clean: str, base: int) -> str:
    dex: list[int] = [0]
    for dg in clean:
        dvv: int = number_digit_value(dg)
        if dvv < 0:
            dvv = ord(dg) - 48
        carry: int = dvv
        kk: int = len(dex) - 1
        while kk >= 0:
            cur: int = dex[kk] * base + carry
            dex[kk] = cur % 10
            carry = cur // 10
            kk -= 1
        while carry > 0:
            dex.insert(0, carry % 10)
            carry = carry // 10
    decstr: str = ''
    for dd in dex:
        decstr += chr(48 + dd)
    lead: int = 0
    while lead + 1 < len(decstr) and decstr[lead] == '0':
        lead += 1
    return decstr[lead:]
