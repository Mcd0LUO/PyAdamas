"""IPv4/IPv6 addresses, networks and interfaces (subset of CPython 3.14 ipaddress).

Uses `int` (32-bit unsigned value) for IPv4 and `big` (arbitrary-precision
128-bit value) for IPv6, matching CPython 3.14's validation rules, RFC 5952
compression, and private/global/reserved prefix tables.

Semantic boundaries:
- `hosts()`, `subnets()`, `address_exclude()`, `summarize_address_range()` and
  `collapse_addresses()` return eager lists rather than lazy generators.
- Zone identifiers (`%eth0`) are parsed and preserved on IPv6Address (stripped
  on network prefixes, matching CPython).
- Cross-version equality returns False; cross-version ordering raises TypeError.
- PyAdamas does not lower builtin `int(obj)` via `__int__` on custom classes;
  use `addr.__int__()` to obtain the integer value of an IPv4Address.
"""

from typing import cast

IPV4LENGTH: int = 32
IPV6LENGTH: int = 128

_IPV4_ALL_ONES: int = 4294967295
_ONE_BIG: big = 1
_IPV6_ALL_ONES: big = (_ONE_BIG << 128) - 1
_IPV6_LIMIT: big = _ONE_BIG << 128
_HEX_LOWER: str = "0123456789abcdef"


class AddressValueError(ValueError):
    pass


class NetmaskValueError(ValueError):
    pass


def _is_digit(c: str) -> bool:
    return c >= "0" and c <= "9"


def _hex_val(c: str) -> int:
    if c >= "0" and c <= "9":
        return ord(c) - 48
    if c >= "a" and c <= "f":
        return ord(c) - 87
    if c >= "A" and c <= "F":
        return ord(c) - 55
    return -1


def _parse_v4_octet(s: str) -> int:
    n = len(s)
    if n == 0:
        raise AddressValueError("Empty octet not permitted")
    if n > 3:
        raise AddressValueError("At most 3 characters permitted in '" + s + "'")
    if n > 1 and s[0] == "0":
        raise AddressValueError("Leading zeros are not permitted in '" + s + "'")
    val = 0
    i = 0
    while i < n:
        c = s[i]
        if not _is_digit(c):
            raise AddressValueError("Only decimal digits permitted in '" + s + "'")
        val = val * 10 + (ord(c) - 48)
        i += 1
    if val > 255:
        raise AddressValueError("Octet " + str(val) + " (> 255) not permitted")
    return val


def _parse_v4_str(s: str) -> int:
    if len(s) == 0:
        raise AddressValueError("Address cannot be empty")
    parts = s.split(".")
    if len(parts) != 4:
        raise AddressValueError("Expected 4 octets in '" + s + "'")
    a = _parse_v4_octet(parts[0])
    b = _parse_v4_octet(parts[1])
    c = _parse_v4_octet(parts[2])
    d = _parse_v4_octet(parts[3])
    return (a << 24) | (b << 16) | (c << 8) | d


def _format_v4(ip: int) -> str:
    return (str((ip >> 24) & 255) + "." + str((ip >> 16) & 255) + "." +
            str((ip >> 8) & 255) + "." + str(ip & 255))


def _v4_mask_from_prefix(prefix: int) -> int:
    if prefix < 0 or prefix > 32:
        raise NetmaskValueError("Prefix length must be in 0..32")
    if prefix == 0:
        return 0
    return (_IPV4_ALL_ONES << (32 - prefix)) & _IPV4_ALL_ONES


def _v4_prefix_from_mask(mask: int) -> int:
    # Return prefixlen if `mask` is contiguous 1s followed by 0s, else -1.
    if mask < 0 or mask > _IPV4_ALL_ONES:
        return -1
    if mask == 0:
        return 0
    if mask == _IPV4_ALL_ONES:
        return 32
    inv = _IPV4_ALL_ONES ^ mask
    if (inv & (inv + 1)) != 0:
        return -1
    cnt = 0
    v = mask
    while v != 0:
        cnt += 1
        v = (v << 1) & _IPV4_ALL_ONES
    return cnt


def _v4_parse_mask_str(s: str) -> tuple[int, int]:
    """Parse '/prefix', '/netmask' or '/hostmask' suffix -> (netmask, prefixlen)."""
    if len(s) == 0:
        raise NetmaskValueError("Empty netmask")
    if s.find(".") < 0:
        i = 0
        while i < len(s):
            if not _is_digit(s[i]):
                raise NetmaskValueError("'" + s + "' is not a valid netmask")
            i += 1
        p = int(s)
        if p < 0 or p > 32:
            raise NetmaskValueError("'" + s + "' is not a valid netmask")
        return (_v4_mask_from_prefix(p), p)
    raw = 0
    try:
        raw = _parse_v4_str(s)
    except AddressValueError:
        raise NetmaskValueError("'" + s + "' is not a valid netmask")
    p = _v4_prefix_from_mask(raw)
    if p >= 0:
        return (raw, p)
    inv = _IPV4_ALL_ONES ^ raw
    p2 = _v4_prefix_from_mask(inv)
    if p2 >= 0:
        return (inv, p2)
    raise NetmaskValueError("'" + s + "' is not a valid netmask")


def _v4_in_prefix(ip: int, base: int, prefix: int) -> bool:
    mask = _v4_mask_from_prefix(prefix)
    return (ip & mask) == base


def _v4_is_private(ip: int) -> bool:
    if ip == 3221225481 or ip == 3221225482:  # 192.0.0.9/32, 192.0.0.10/32
        return False
    return (
        _v4_in_prefix(ip, 0, 8) or             # 0.0.0.0/8
        _v4_in_prefix(ip, 167772160, 8) or     # 10.0.0.0/8
        _v4_in_prefix(ip, 2130706432, 8) or    # 127.0.0.0/8
        _v4_in_prefix(ip, 2851995648, 16) or   # 169.254.0.0/16
        _v4_in_prefix(ip, 2886729728, 12) or   # 172.16.0.0/12
        _v4_in_prefix(ip, 3221225472, 24) or   # 192.0.0.0/24
        _v4_in_prefix(ip, 3221225642, 31) or   # 192.0.0.170/31
        _v4_in_prefix(ip, 3221225984, 24) or   # 192.0.2.0/24
        _v4_in_prefix(ip, 3232235520, 16) or   # 192.168.0.0/16
        _v4_in_prefix(ip, 3323068416, 15) or   # 198.18.0.0/15
        _v4_in_prefix(ip, 3325256704, 24) or   # 198.51.100.0/24
        _v4_in_prefix(ip, 3405803776, 24) or   # 203.0.113.0/24
        _v4_in_prefix(ip, 4026531840, 4) or    # 240.0.0.0/4
        ip == _IPV4_ALL_ONES                   # 255.255.255.255/32
    )


def _v4_is_global(ip: int) -> bool:
    if _v4_in_prefix(ip, 1681915904, 10):     # 100.64.0.0/10
        return False
    return not _v4_is_private(ip)


def v4_int_to_packed(address: int) -> bytes:
    if address < 0 or address > _IPV4_ALL_ONES:
        raise ValueError("Address negative or too large for IPv4")
    return bytes([
        (address >> 24) & 255,
        (address >> 16) & 255,
        (address >> 8) & 255,
        address & 255,
    ])


def _v6_mask_from_prefix(prefix: int) -> big:
    if prefix < 0 or prefix > 128:
        raise NetmaskValueError("Prefix length must be in 0..128")
    if prefix == 0:
        return 0
    return (_IPV6_ALL_ONES << (128 - prefix)) & _IPV6_ALL_ONES


def _v6_prefix_from_mask(mask: big) -> int:
    if mask < 0 or mask > _IPV6_ALL_ONES:
        return -1
    if mask == 0:
        return 0
    if mask == _IPV6_ALL_ONES:
        return 128
    inv: big = _IPV6_ALL_ONES ^ mask
    if (inv & (inv + 1)) != 0:
        return -1
    cnt = 0
    v: big = mask
    while v != 0:
        cnt += 1
        v = (v << 1) & _IPV6_ALL_ONES
    return cnt


def _parse_hextet(s: str) -> int:
    n = len(s)
    if n == 0 or n > 4:
        raise AddressValueError("At most 4 characters permitted in '" + s + "'")
    val = 0
    i = 0
    while i < n:
        d = _hex_val(s[i])
        if d < 0:
            raise AddressValueError("Only hex digits permitted in '" + s + "'")
        val = (val << 4) | d
        i += 1
    return val


def _parse_v6_group_list(parts: list[str], allow_v4: bool) -> list[int]:
    out: list[int] = []
    n = len(parts)
    i = 0
    while i < n:
        p = parts[i]
        if p.find(".") >= 0:
            if (not allow_v4) or i != n - 1:
                raise AddressValueError("IPv4 segment only permitted at end of IPv6 address")
            v4 = _parse_v4_str(p)
            out.append((v4 >> 16) & 65535)
            out.append(v4 & 65535)
        else:
            out.append(_parse_hextet(p))
        i += 1
    return out


def _parse_v6_str(s: str) -> tuple[big, str]:
    if len(s) == 0:
        raise AddressValueError("Address cannot be empty")
    scope = ""
    pct = s.find("%")
    addr_s = s
    if pct >= 0:
        addr_s = s[:pct]
        scope = s[pct + 1:]
        if len(scope) == 0 or scope.find("%") >= 0:
            raise AddressValueError("Invalid scope id in '" + s + "'")
    if len(addr_s) == 0:
        raise AddressValueError("Address cannot be empty")
    dcol = addr_s.find("::")
    hextets: list[int] = []
    if dcol >= 0:
        if addr_s.find("::", dcol + 2) >= 0:
            raise AddressValueError("At most one '::' permitted in '" + s + "'")
        left_s = addr_s[:dcol]
        right_s = addr_s[dcol + 2:]
        if left_s.startswith(":") or left_s.endswith(":"):
            raise AddressValueError("Leading/trailing ':' not permitted in '" + s + "'")
        if right_s.startswith(":") or right_s.endswith(":"):
            raise AddressValueError("Leading/trailing ':' not permitted in '" + s + "'")
        left_h: list[int] = [] if len(left_s) == 0 else _parse_v6_group_list(left_s.split(":"), False)
        right_h: list[int] = [] if len(right_s) == 0 else _parse_v6_group_list(right_s.split(":"), True)
        if len(left_h) + len(right_h) >= 8:
            raise AddressValueError("Too many parts in '" + s + "'")
        missing = 8 - len(left_h) - len(right_h)
        for h in left_h:
            hextets.append(h)
        k = 0
        while k < missing:
            hextets.append(0)
            k += 1
        for h in right_h:
            hextets.append(h)
    else:
        hextets = _parse_v6_group_list(addr_s.split(":"), True)
        if len(hextets) != 8:
            raise AddressValueError("Expected 8 hextets in '" + s + "'")
    acc: big = 0
    for h in hextets:
        acc = (acc << 16) | cast_big(h)
    return (acc, scope)


def _v6_hextets(ip: big) -> list[int]:
    out: list[int] = [0, 0, 0, 0, 0, 0, 0, 0]
    v: big = ip
    i = 7
    while i >= 0:
        out[i] = cast_i64(v & 65535)
        v = v >> 16
        i -= 1
    return out


def _hex_trim(v: int) -> str:
    if v == 0:
        return "0"
    out = ""
    x = v
    while x > 0:
        out = _HEX_LOWER[x & 15] + out
        x = x >> 4
    return out


def _hex_pad4(v: int) -> str:
    return (_HEX_LOWER[(v >> 12) & 15] + _HEX_LOWER[(v >> 8) & 15] +
            _HEX_LOWER[(v >> 4) & 15] + _HEX_LOWER[v & 15])


def _format_v6_exploded(ip: big, scope: str) -> str:
    hs = _v6_hextets(ip)
    parts: list[str] = []
    for h in hs:
        parts.append(_hex_pad4(h))
    res = ":".join(parts)
    if len(scope) > 0:
        res = res + "%" + scope
    return res


def _format_v6_compressed(ip: big, scope: str) -> str:
    hs = _v6_hextets(ip)
    best_start = -1
    best_len = 0
    i = 0
    while i < 8:
        if hs[i] == 0:
            j = i
            while j < 8 and hs[j] == 0:
                j += 1
            rlen = j - i
            if rlen > best_len and rlen >= 2:
                best_start = i
                best_len = rlen
            i = j
        else:
            i += 1
    if best_start < 0:
        parts: list[str] = []
        for h in hs:
            parts.append(_hex_trim(h))
        res = ":".join(parts)
    else:
        left: list[str] = []
        k = 0
        while k < best_start:
            left.append(_hex_trim(hs[k]))
            k += 1
        right: list[str] = []
        k = best_start + best_len
        while k < 8:
            right.append(_hex_trim(hs[k]))
            k += 1
        res = ":".join(left) + "::" + ":".join(right)
    if len(scope) > 0:
        res = res + "%" + scope
    return res


def v6_int_to_packed(address: big) -> bytes:
    if address < 0 or address > _IPV6_ALL_ONES:
        raise ValueError("Address negative or too large for IPv6")
    bs: list[int] = [0] * 16
    v: big = address
    i = 15
    while i >= 0:
        bs[i] = cast_i64(v & 255)
        v = v >> 8
        i -= 1
    return bytes(bs)


def _v6_packed_to_big(data: bytes) -> big:
    if len(data) != 16:
        raise AddressValueError("Expected 16 bytes for IPv6 address")
    acc: big = 0
    i = 0
    while i < 16:
        acc = (acc << 8) | cast_big(data[i])
        i += 1
    return acc


def _v6_prefix_match(ip: big, base_str: str, prefix: int) -> bool:
    base, _ = _parse_v6_str(base_str)
    mask: big = _v6_mask_from_prefix(prefix)
    return (ip & mask) == base


def _v6_is_private(ip: big) -> bool:
    ex1, _ = _parse_v6_str("2001:1::1")
    ex2, _ = _parse_v6_str("2001:1::2")
    if ip == ex1 or ip == ex2:
        return False
    if _v6_prefix_match(ip, "2001:3::", 32):
        return False
    if _v6_prefix_match(ip, "2001:4:112::", 48):
        return False
    if _v6_prefix_match(ip, "2001:20::", 28):
        return False
    if _v6_prefix_match(ip, "2001:30::", 28):
        return False
    return (
        ip == 0 or
        ip == 1 or
        _v6_prefix_match(ip, "::ffff:0:0", 96) or
        _v6_prefix_match(ip, "64:ff9b:1::", 48) or
        _v6_prefix_match(ip, "100::", 64) or
        _v6_prefix_match(ip, "2001::", 23) or
        _v6_prefix_match(ip, "2001:db8::", 32) or
        _v6_prefix_match(ip, "2002::", 16) or
        _v6_prefix_match(ip, "3fff::", 20) or
        _v6_prefix_match(ip, "fc00::", 7) or
        _v6_prefix_match(ip, "fe80::", 10)
    )


def _v6_is_reserved(ip: big) -> bool:
    return (
        _v6_prefix_match(ip, "::", 8) or
        _v6_prefix_match(ip, "100::", 8) or
        _v6_prefix_match(ip, "200::", 7) or
        _v6_prefix_match(ip, "400::", 6) or
        _v6_prefix_match(ip, "800::", 5) or
        _v6_prefix_match(ip, "1000::", 4) or
        _v6_prefix_match(ip, "4000::", 3) or
        _v6_prefix_match(ip, "6000::", 3) or
        _v6_prefix_match(ip, "8000::", 3) or
        _v6_prefix_match(ip, "a000::", 3) or
        _v6_prefix_match(ip, "c000::", 3) or
        _v6_prefix_match(ip, "e000::", 4) or
        _v6_prefix_match(ip, "f000::", 5) or
        _v6_prefix_match(ip, "f800::", 6) or
        _v6_prefix_match(ip, "fe00::", 9)
    )


def _v6_parse_mask_str(s: str) -> tuple[big, int]:
    if len(s) == 0:
        raise NetmaskValueError("Empty netmask")
    i = 0
    while i < len(s):
        if not _is_digit(s[i]):
            raise NetmaskValueError("'" + s + "' is not a valid netmask")
        i += 1
    p = int(s)
    if p < 0 or p > 128:
        raise NetmaskValueError("'" + s + "' is not a valid netmask")
    return (_v6_mask_from_prefix(p), p)


def _v4_bit_length(x: int) -> int:
    n = 0
    v = x
    while v > 0:
        n += 1
        v = v >> 1
    return n


def _v4_trailing_zeros(x: int) -> int:
    if x == 0:
        return 32
    n = 0
    v = x
    while (v & 1) == 0:
        n += 1
        v = v >> 1
    return n


def _v6_bit_length(x: big) -> int:
    n = 0
    v: big = x
    while v > 0:
        n += 1
        v = v >> 1
    return n


def _v6_trailing_zeros(x: big) -> int:
    if x == 0:
        return 128
    n = 0
    v: big = x
    while (v & 1) == 0:
        n += 1
        v = v >> 1
    return n


class IPv4Address:
    version: int
    max_prefixlen: int
    _ip: int

    def __init__(self, address: object) -> None:
        self.version = 4
        self.max_prefixlen = 32
        if isinstance(address, IPv4Address):
            prev4: IPv4Address = address
            self._ip = prev4._ip
        elif isinstance(address, str):
            s4: str = address
            self._ip = _parse_v4_str(s4)
        elif isinstance(address, bytes):
            b: bytes = address
            if len(b) != 4:
                raise AddressValueError("Expected 4 bytes for IPv4 address")
            self._ip = (b[0] << 24) | (b[1] << 16) | (b[2] << 8) | b[3]
        else:
            v: int = address
            if v < 0 or v > _IPV4_ALL_ONES:
                raise AddressValueError("Address negative or too large for IPv4")
            self._ip = v

    @property
    def packed(self) -> bytes:
        return v4_int_to_packed(self._ip)

    @property
    def compressed(self) -> str:
        return _format_v4(self._ip)

    @property
    def exploded(self) -> str:
        return _format_v4(self._ip)

    @property
    def reverse_pointer(self) -> str:
        ip = self._ip
        return (str(ip & 255) + "." + str((ip >> 8) & 255) + "." +
                str((ip >> 16) & 255) + "." + str((ip >> 24) & 255) +
                ".in-addr.arpa")

    @property
    def is_multicast(self) -> bool:
        return _v4_in_prefix(self._ip, 3758096384, 4)  # 224.0.0.0/4

    @property
    def is_private(self) -> bool:
        return _v4_is_private(self._ip)

    @property
    def is_global(self) -> bool:
        return _v4_is_global(self._ip)

    @property
    def is_unspecified(self) -> bool:
        return self._ip == 0

    @property
    def is_reserved(self) -> bool:
        return _v4_in_prefix(self._ip, 4026531840, 4)  # 240.0.0.0/4

    @property
    def is_loopback(self) -> bool:
        return _v4_in_prefix(self._ip, 2130706432, 8)  # 127.0.0.0/8

    @property
    def is_link_local(self) -> bool:
        return _v4_in_prefix(self._ip, 2851995648, 16)  # 169.254.0.0/16

    def __int__(self) -> int:
        return self._ip

    def __str__(self) -> str:
        return _format_v4(self._ip)

    def __repr__(self) -> str:
        return "IPv4Address('" + _format_v4(self._ip) + "')"

    def __hash__(self) -> int:
        return self._ip

    def __eq__(self, other: object) -> bool:
        if isinstance(other, IPv4Address):
            o: IPv4Address = other
            return self._ip == o._ip
        return False

    def __ne__(self, other: object) -> bool:
        return not self.__eq__(other)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, IPv4Address):
            raise TypeError("IPv4Address cannot be compared with another type")
        o: IPv4Address = other
        return self._ip < o._ip

    def __le__(self, other: object) -> bool:
        if not isinstance(other, IPv4Address):
            raise TypeError("IPv4Address cannot be compared with another type")
        o: IPv4Address = other
        return self._ip <= o._ip

    def __gt__(self, other: object) -> bool:
        if not isinstance(other, IPv4Address):
            raise TypeError("IPv4Address cannot be compared with another type")
        o: IPv4Address = other
        return self._ip > o._ip

    def __ge__(self, other: object) -> bool:
        if not isinstance(other, IPv4Address):
            raise TypeError("IPv4Address cannot be compared with another type")
        o: IPv4Address = other
        return self._ip >= o._ip

    def __add__(self, n: int) -> "IPv4Address":
        return IPv4Address(self._ip + n)

    def __sub__(self, n: int) -> "IPv4Address":
        return IPv4Address(self._ip - n)


class IPv6Address:
    version: int
    max_prefixlen: int
    _ip: big
    scope_id: str

    def __init__(self, address: object) -> None:
        self.version = 6
        self.max_prefixlen = 128
        self.scope_id = ""
        if isinstance(address, IPv6Address):
            o: IPv6Address = address
            self._ip = o._ip
            self.scope_id = o.scope_id
        elif isinstance(address, str):
            s6: str = address
            val, sc = _parse_v6_str(s6)
            self._ip = val
            self.scope_id = sc
        elif isinstance(address, bytes):
            b6: bytes = address
            self._ip = _v6_packed_to_big(b6)
        else:
            v: big = address
            if v < 0 or v > _IPV6_ALL_ONES:
                raise AddressValueError("Address negative or too large for IPv6")
            self._ip = v

    @property
    def packed(self) -> bytes:
        return v6_int_to_packed(self._ip)

    @property
    def compressed(self) -> str:
        return _format_v6_compressed(self._ip, self.scope_id)

    @property
    def exploded(self) -> str:
        return _format_v6_exploded(self._ip, self.scope_id)

    @property
    def reverse_pointer(self) -> str:
        parts: list[str] = []
        v: big = self._ip
        i = 0
        while i < 32:
            parts.append(_HEX_LOWER[cast_i64(v & 15)])
            v = v >> 4
            i += 1
        return ".".join(parts) + ".ip6.arpa"

    @property
    def ipv4_mapped(self) -> object:
        if (self._ip >> 32) != 65535:
            return None
        return IPv4Address(cast_i64(self._ip & _IPV4_ALL_ONES))

    @property
    def sixtofour(self) -> object:
        if (self._ip >> 112) != 8194:  # 0x2002
            return None
        return IPv4Address(cast_i64((self._ip >> 80) & _IPV4_ALL_ONES))

    @property
    def teredo(self) -> object:
        if (self._ip >> 96) != 536936448:  # 0x20010000
            return None
        srv = IPv4Address(cast_i64((self._ip >> 64) & _IPV4_ALL_ONES))
        cli = IPv4Address(cast_i64((self._ip & _IPV4_ALL_ONES) ^ _IPV4_ALL_ONES))
        return (srv, cli)

    @property
    def is_multicast(self) -> bool:
        return _v6_prefix_match(self._ip, "ff00::", 8)

    @property
    def is_private(self) -> bool:
        return _v6_is_private(self._ip)

    @property
    def is_global(self) -> bool:
        return not _v6_is_private(self._ip)

    @property
    def is_unspecified(self) -> bool:
        return self._ip == 0

    @property
    def is_reserved(self) -> bool:
        return _v6_is_reserved(self._ip)

    @property
    def is_loopback(self) -> bool:
        return self._ip == 1

    @property
    def is_link_local(self) -> bool:
        return _v6_prefix_match(self._ip, "fe80::", 10)

    @property
    def is_site_local(self) -> bool:
        return _v6_prefix_match(self._ip, "fec0::", 10)

    def __str__(self) -> str:
        return _format_v6_compressed(self._ip, self.scope_id)

    def __repr__(self) -> str:
        return "IPv6Address('" + _format_v6_compressed(self._ip, self.scope_id) + "')"

    def __hash__(self) -> int:
        hi = cast_i64((self._ip >> 64) & 9223372036854775807)
        lo = cast_i64(self._ip & 9223372036854775807)
        return (hi * 31 + lo) ^ len(self.scope_id)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, IPv6Address):
            o: IPv6Address = other
            return self._ip == o._ip and self.scope_id == o.scope_id
        return False

    def __ne__(self, other: object) -> bool:
        return not self.__eq__(other)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, IPv6Address):
            raise TypeError("IPv6Address cannot be compared with another type")
        o: IPv6Address = other
        if self._ip != o._ip:
            return self._ip < o._ip
        return self.scope_id < o.scope_id

    def __le__(self, other: object) -> bool:
        if not isinstance(other, IPv6Address):
            raise TypeError("IPv6Address cannot be compared with another type")
        o: IPv6Address = other
        if self._ip != o._ip:
            return self._ip <= o._ip
        return self.scope_id <= o.scope_id

    def __gt__(self, other: object) -> bool:
        if not isinstance(other, IPv6Address):
            raise TypeError("IPv6Address cannot be compared with another type")
        o: IPv6Address = other
        if self._ip != o._ip:
            return self._ip > o._ip
        return self.scope_id > o.scope_id

    def __ge__(self, other: object) -> bool:
        if not isinstance(other, IPv6Address):
            raise TypeError("IPv6Address cannot be compared with another type")
        o: IPv6Address = other
        if self._ip != o._ip:
            return self._ip >= o._ip
        return self.scope_id >= o.scope_id

    def __add__(self, n: int) -> "IPv6Address":
        return IPv6Address(self._ip + cast_big(n))

    def __sub__(self, n: int) -> "IPv6Address":
        return IPv6Address(self._ip - cast_big(n))


class IPv4Network:
    version: int
    max_prefixlen: int
    network_address: IPv4Address
    broadcast_address: IPv4Address
    netmask: IPv4Address
    hostmask: IPv4Address
    prefixlen: int
    _base: int
    _mask: int

    def __init__(self, address: object, strict: bool = True) -> None:
        self.version = 4
        self.max_prefixlen = 32
        addr_ip = 0
        mask = _IPV4_ALL_ONES
        plen = 32
        if isinstance(address, IPv4Network):
            o: IPv4Network = address
            addr_ip = o._base
            mask = o._mask
            plen = o.prefixlen
        elif isinstance(address, str):
            s: str = address
            slash = s.find("/")
            if slash < 0:
                addr_ip = _parse_v4_str(s)
            else:
                if s.find("/", slash + 1) >= 0:
                    raise AddressValueError("Only one '/' permitted in '" + s + "'")
                addr_ip = _parse_v4_str(s[:slash])
                mask, plen = _v4_parse_mask_str(s[slash + 1:])
        else:
            addr_ip = IPv4Address(address)._ip
        masked = addr_ip & mask
        if strict and masked != addr_ip:
            raise ValueError(_format_v4(addr_ip) + "/" + str(plen) + " has host bits set")
        self._base = masked
        self._mask = mask
        self.prefixlen = plen
        self.network_address = IPv4Address(masked)
        self.netmask = IPv4Address(mask)
        hm = _IPV4_ALL_ONES ^ mask
        self.hostmask = IPv4Address(hm)
        self.broadcast_address = IPv4Address(masked | hm)

    @property
    def num_addresses(self) -> int:
        return 1 << (32 - self.prefixlen)

    @property
    def with_prefixlen(self) -> str:
        return _format_v4(self._base) + "/" + str(self.prefixlen)

    @property
    def with_netmask(self) -> str:
        return _format_v4(self._base) + "/" + _format_v4(self._mask)

    @property
    def with_hostmask(self) -> str:
        return _format_v4(self._base) + "/" + _format_v4(_IPV4_ALL_ONES ^ self._mask)

    @property
    def is_private(self) -> bool:
        return self.network_address.is_private and self.broadcast_address.is_private

    @property
    def is_global(self) -> bool:
        return self.network_address.is_global and self.broadcast_address.is_global

    @property
    def is_multicast(self) -> bool:
        return self.network_address.is_multicast and self.broadcast_address.is_multicast

    @property
    def is_loopback(self) -> bool:
        return self.network_address.is_loopback and self.broadcast_address.is_loopback

    @property
    def is_link_local(self) -> bool:
        return self.network_address.is_link_local and self.broadcast_address.is_link_local

    @property
    def is_reserved(self) -> bool:
        return self.network_address.is_reserved and self.broadcast_address.is_reserved

    @property
    def is_unspecified(self) -> bool:
        return self.network_address.is_unspecified and self.broadcast_address.is_unspecified

    def hosts(self) -> list[IPv4Address]:
        out: list[IPv4Address] = []
        if self.prefixlen == 32:
            out.append(self.network_address)
            return out
        if self.prefixlen == 31:
            out.append(self.network_address)
            out.append(self.broadcast_address)
            return out
        cur = self._base + 1
        end = self.broadcast_address._ip
        while cur < end:
            out.append(IPv4Address(cur))
            cur += 1
        return out

    def subnets(self, prefixlen_diff: int = 1, new_prefix: int = -1) -> list["IPv4Network"]:
        target = self.prefixlen + prefixlen_diff
        if new_prefix >= 0:
            if new_prefix < self.prefixlen:
                raise ValueError("new prefix must be longer")
            target = new_prefix
        if target > 32:
            raise ValueError("prefix length diff invalid")
        if target < self.prefixlen:
            raise ValueError("prefix length diff must be positive")
        step = 1 << (32 - target)
        cur = self._base
        end = self.broadcast_address._ip
        out: list[IPv4Network] = []
        while cur <= end:
            out.append(IPv4Network(_format_v4(cur) + "/" + str(target)))
            cur += step
        return out

    def supernet(self, prefixlen_diff: int = 1, new_prefix: int = -1) -> "IPv4Network":
        target = self.prefixlen - prefixlen_diff
        if new_prefix >= 0:
            if new_prefix > self.prefixlen:
                raise ValueError("new prefix must be shorter")
            target = new_prefix
        if target < 0:
            raise ValueError("prefix length diff invalid")
        return IPv4Network(_format_v4(self._base) + "/" + str(target), False)

    def overlaps(self, other: "IPv4Network") -> bool:
        return (self.network_address._ip <= other.broadcast_address._ip and
                other.network_address._ip <= self.broadcast_address._ip)

    def subnet_of(self, other: "IPv4Network") -> bool:
        return (other.network_address._ip <= self.network_address._ip and
                self.broadcast_address._ip <= other.broadcast_address._ip)

    def supernet_of(self, other: "IPv4Network") -> bool:
        return other.subnet_of(self)

    def address_exclude(self, other: "IPv4Network") -> list["IPv4Network"]:
        if not other.subnet_of(self):
            raise ValueError(str(other) + " is not contained in " + str(self))
        if other._base == self._base and other.prefixlen == self.prefixlen:
            return []
        res: list[IPv4Network] = []
        s1_list = self.subnets(1)
        s1 = s1_list[0]
        s2 = s1_list[1]
        while s1 != other and s2 != other:
            if other.subnet_of(s1):
                res.append(s2)
                nxt = s1.subnets(1)
                s1 = nxt[0]
                s2 = nxt[1]
            else:
                res.append(s1)
                nxt = s2.subnets(1)
                s1 = nxt[0]
                s2 = nxt[1]
        if s1 == other:
            res.append(s2)
        else:
            res.append(s1)
        return res

    def __contains__(self, item: object) -> bool:
        if isinstance(item, IPv4Address):
            a4: IPv4Address = item
            return (a4._ip & self._mask) == self._base
        if isinstance(item, IPv4Network):
            n4: IPv4Network = item
            return n4.subnet_of(self)
        return False

    def __str__(self) -> str:
        return self.with_prefixlen

    def __repr__(self) -> str:
        return "IPv4Network('" + self.with_prefixlen + "')"

    def __hash__(self) -> int:
        return self._base ^ (self.prefixlen * 2654435761)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, IPv4Network):
            o: IPv4Network = other
            return self._base == o._base and self.prefixlen == o.prefixlen
        return False

    def __ne__(self, other: object) -> bool:
        return not self.__eq__(other)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, IPv4Network):
            raise TypeError("IPv4Network cannot be compared with another type")
        o: IPv4Network = other
        if self._base != o._base:
            return self._base < o._base
        return self.prefixlen < o.prefixlen


class IPv6Network:
    version: int
    max_prefixlen: int
    network_address: IPv6Address
    broadcast_address: IPv6Address
    netmask: IPv6Address
    hostmask: IPv6Address
    prefixlen: int
    _base: big
    _mask: big

    def __init__(self, address: object, strict: bool = True) -> None:
        self.version = 6
        self.max_prefixlen = 128
        addr_ip: big = 0
        mask: big = _IPV6_ALL_ONES
        plen = 128
        if isinstance(address, IPv6Network):
            o: IPv6Network = address
            addr_ip = o._base
            mask = o._mask
            plen = o.prefixlen
        elif isinstance(address, str):
            s: str = address
            slash = s.find("/")
            if slash < 0:
                addr_ip, _ = _parse_v6_str(s)
            else:
                if s.find("/", slash + 1) >= 0:
                    raise AddressValueError("Only one '/' permitted in '" + s + "'")
                addr_ip, _ = _parse_v6_str(s[:slash])
                mask, plen = _v6_parse_mask_str(s[slash + 1:])
        else:
            addr_ip = IPv6Address(address)._ip
        masked: big = addr_ip & mask
        if strict and masked != addr_ip:
            raise ValueError(_format_v6_compressed(addr_ip, "") + "/" + str(plen) + " has host bits set")
        self._base = masked
        self._mask = mask
        self.prefixlen = plen
        self.network_address = IPv6Address(masked)
        self.netmask = IPv6Address(mask)
        hm: big = _IPV6_ALL_ONES ^ mask
        self.hostmask = IPv6Address(hm)
        self.broadcast_address = IPv6Address(masked | hm)

    @property
    def num_addresses(self) -> big:
        return _ONE_BIG << (128 - self.prefixlen)

    @property
    def with_prefixlen(self) -> str:
        return _format_v6_compressed(self._base, "") + "/" + str(self.prefixlen)

    @property
    def with_netmask(self) -> str:
        return _format_v6_compressed(self._base, "") + "/" + _format_v6_compressed(self._mask, "")

    @property
    def with_hostmask(self) -> str:
        return (_format_v6_compressed(self._base, "") + "/" +
                _format_v6_compressed(_IPV6_ALL_ONES ^ self._mask, ""))

    @property
    def is_private(self) -> bool:
        return self.network_address.is_private and self.broadcast_address.is_private

    @property
    def is_global(self) -> bool:
        return self.network_address.is_global and self.broadcast_address.is_global

    @property
    def is_multicast(self) -> bool:
        return self.network_address.is_multicast and self.broadcast_address.is_multicast

    @property
    def is_loopback(self) -> bool:
        return self.network_address.is_loopback and self.broadcast_address.is_loopback

    @property
    def is_link_local(self) -> bool:
        return self.network_address.is_link_local and self.broadcast_address.is_link_local

    @property
    def is_reserved(self) -> bool:
        return self.network_address.is_reserved and self.broadcast_address.is_reserved

    @property
    def is_unspecified(self) -> bool:
        return self.network_address.is_unspecified and self.broadcast_address.is_unspecified

    def subnets(self, prefixlen_diff: int = 1, new_prefix: int = -1) -> list["IPv6Network"]:
        target = self.prefixlen + prefixlen_diff
        if new_prefix >= 0:
            if new_prefix < self.prefixlen:
                raise ValueError("new prefix must be longer")
            target = new_prefix
        if target > 128:
            raise ValueError("prefix length diff invalid")
        if target < self.prefixlen:
            raise ValueError("prefix length diff must be positive")
        step: big = _ONE_BIG << (128 - target)
        cur: big = self._base
        end: big = self.broadcast_address._ip
        out: list[IPv6Network] = []
        while cur <= end:
            out.append(IPv6Network(_format_v6_compressed(cur, "") + "/" + str(target)))
            cur = cur + step
        return out

    def supernet(self, prefixlen_diff: int = 1, new_prefix: int = -1) -> "IPv6Network":
        target = self.prefixlen - prefixlen_diff
        if new_prefix >= 0:
            if new_prefix > self.prefixlen:
                raise ValueError("new prefix must be shorter")
            target = new_prefix
        if target < 0:
            raise ValueError("prefix length diff invalid")
        return IPv6Network(_format_v6_compressed(self._base, "") + "/" + str(target), False)

    def overlaps(self, other: "IPv6Network") -> bool:
        return (self.network_address._ip <= other.broadcast_address._ip and
                other.network_address._ip <= self.broadcast_address._ip)

    def subnet_of(self, other: "IPv6Network") -> bool:
        return (other.network_address._ip <= self.network_address._ip and
                self.broadcast_address._ip <= other.broadcast_address._ip)

    def supernet_of(self, other: "IPv6Network") -> bool:
        return other.subnet_of(self)

    def address_exclude(self, other: "IPv6Network") -> list["IPv6Network"]:
        if not other.subnet_of(self):
            raise ValueError(str(other) + " is not contained in " + str(self))
        if other._base == self._base and other.prefixlen == self.prefixlen:
            return []
        res: list[IPv6Network] = []
        s1_list = self.subnets(1)
        s1 = s1_list[0]
        s2 = s1_list[1]
        while s1 != other and s2 != other:
            if other.subnet_of(s1):
                res.append(s2)
                nxt = s1.subnets(1)
                s1 = nxt[0]
                s2 = nxt[1]
            else:
                res.append(s1)
                nxt = s2.subnets(1)
                s1 = nxt[0]
                s2 = nxt[1]
        if s1 == other:
            res.append(s2)
        else:
            res.append(s1)
        return res

    def __contains__(self, item: object) -> bool:
        if isinstance(item, IPv6Address):
            a6: IPv6Address = item
            return (a6._ip & self._mask) == self._base
        if isinstance(item, IPv6Network):
            n6: IPv6Network = item
            return n6.subnet_of(self)
        return False

    def __str__(self) -> str:
        return self.with_prefixlen

    def __repr__(self) -> str:
        return "IPv6Network('" + self.with_prefixlen + "')"

    def __hash__(self) -> int:
        return self.network_address.__hash__() ^ (self.prefixlen * 1315423911)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, IPv6Network):
            o: IPv6Network = other
            return self._base == o._base and self.prefixlen == o.prefixlen
        return False

    def __ne__(self, other: object) -> bool:
        return not self.__eq__(other)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, IPv6Network):
            raise TypeError("IPv6Network cannot be compared with another type")
        o: IPv6Network = other
        if self._base != o._base:
            return self._base < o._base
        return self.prefixlen < o.prefixlen


class IPv4Interface:
    version: int
    max_prefixlen: int
    ip: IPv4Address
    network: IPv4Network

    def __init__(self, address: object) -> None:
        self.version = 4
        self.max_prefixlen = 32
        if isinstance(address, str):
            s: str = address
            slash = s.find("/")
            if slash < 0:
                self.ip = IPv4Address(s)
                self.network = IPv4Network(s + "/32", False)
            else:
                self.ip = IPv4Address(s[:slash])
                self.network = IPv4Network(s, False)
        else:
            self.ip = IPv4Address(address)
            self.network = IPv4Network(str(self.ip) + "/32", False)

    @property
    def with_prefixlen(self) -> str:
        return str(self.ip) + "/" + str(self.network.prefixlen)

    @property
    def with_netmask(self) -> str:
        return str(self.ip) + "/" + str(self.network.netmask)

    @property
    def with_hostmask(self) -> str:
        return str(self.ip) + "/" + str(self.network.hostmask)

    def __str__(self) -> str:
        return self.with_prefixlen

    def __repr__(self) -> str:
        return "IPv4Interface('" + self.with_prefixlen + "')"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, IPv4Interface):
            o: IPv4Interface = other
            return self.ip == o.ip and self.network == o.network
        return False


class IPv6Interface:
    version: int
    max_prefixlen: int
    ip: IPv6Address
    network: IPv6Network

    def __init__(self, address: object) -> None:
        self.version = 6
        self.max_prefixlen = 128
        if isinstance(address, str):
            s: str = address
            slash = s.find("/")
            if slash < 0:
                self.ip = IPv6Address(s)
                self.network = IPv6Network(s.split("%")[0] + "/128", False)
            else:
                self.ip = IPv6Address(s[:slash])
                self.network = IPv6Network(s[:slash].split("%")[0] + s[slash:], False)
        else:
            self.ip = IPv6Address(address)
            self.network = IPv6Network(_format_v6_compressed(self.ip._ip, "") + "/128", False)

    @property
    def with_prefixlen(self) -> str:
        return str(self.ip) + "/" + str(self.network.prefixlen)

    @property
    def with_netmask(self) -> str:
        return str(self.ip) + "/" + str(self.network.netmask)

    @property
    def with_hostmask(self) -> str:
        return str(self.ip) + "/" + str(self.network.hostmask)

    def __str__(self) -> str:
        return self.with_prefixlen

    def __repr__(self) -> str:
        return "IPv6Interface('" + self.with_prefixlen + "')"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, IPv6Interface):
            o: IPv6Interface = other
            return self.ip == o.ip and self.network == o.network
        return False


def ip_address(address: object) -> object:
    if isinstance(address, IPv4Address) or isinstance(address, IPv6Address):
        return address
    if isinstance(address, bytes):
        b: bytes = address
        if len(b) == 4:
            return IPv4Address(b)
        if len(b) == 16:
            return IPv6Address(b)
        raise ValueError("Invalid byte length for IP address")
    if isinstance(address, str):
        s: str = address
        if s.find(":") >= 0:
            return IPv6Address(s)
        return IPv4Address(s)
    v: int = address
    if v >= 0 and v <= _IPV4_ALL_ONES:
        return IPv4Address(v)
    return IPv6Address(cast_big(v))


def ip_network(address: object, strict: bool = True) -> object:
    if isinstance(address, IPv4Network) or isinstance(address, IPv6Network):
        return address
    if isinstance(address, str):
        s: str = address
        if s.find(":") >= 0:
            return IPv6Network(s, strict)
        return IPv4Network(s, strict)
    if isinstance(address, IPv4Address):
        return IPv4Network(address, strict)
    if isinstance(address, IPv6Address):
        return IPv6Network(address, strict)
    raise ValueError("Unsupported address for ip_network")


def ip_interface(address: object) -> object:
    if isinstance(address, IPv4Interface) or isinstance(address, IPv6Interface):
        return address
    if isinstance(address, str):
        s: str = address
        if s.find(":") >= 0:
            return IPv6Interface(s)
        return IPv4Interface(s)
    if isinstance(address, IPv4Address):
        return IPv4Interface(address)
    if isinstance(address, IPv6Address):
        return IPv6Interface(address)
    raise ValueError("Unsupported address for ip_interface")


def summarize_address_range_v4(first: IPv4Address, last: IPv4Address) -> list[IPv4Network]:
    if first._ip > last._ip:
        raise ValueError("last must be >= first")
    out: list[IPv4Network] = []
    start = first._ip
    end = last._ip
    while start <= end:
        nbits = _v4_trailing_zeros(start)
        rem = end - start + 1
        maxdiff = _v4_bit_length(rem) - 1
        if nbits > maxdiff:
            nbits = maxdiff
        plen = 32 - nbits
        out.append(IPv4Network(_format_v4(start) + "/" + str(plen)))
        start += 1 << nbits
    return out


def summarize_address_range_v6(first: IPv6Address, last: IPv6Address) -> list[IPv6Network]:
    if first._ip > last._ip:
        raise ValueError("last must be >= first")
    out: list[IPv6Network] = []
    start: big = first._ip
    end: big = last._ip
    while start <= end:
        nbits = _v6_trailing_zeros(start)
        rem: big = end - start + 1
        maxdiff = _v6_bit_length(rem) - 1
        if nbits > maxdiff:
            nbits = maxdiff
        plen = 128 - nbits
        out.append(IPv6Network(_format_v6_compressed(start, "") + "/" + str(plen)))
        start = start + (_ONE_BIG << nbits)
    return out


def summarize_address_range(first: object, last: object) -> object:
    if isinstance(first, IPv4Address) and isinstance(last, IPv4Address):
        f4: IPv4Address = first
        l4: IPv4Address = last
        return summarize_address_range_v4(f4, l4)
    if isinstance(first, IPv6Address) and isinstance(last, IPv6Address):
        f6: IPv6Address = first
        l6: IPv6Address = last
        return summarize_address_range_v6(f6, l6)
    raise TypeError("first and last must be IP addresses of the same version")


def collapse_addresses_v4(nets: list[IPv4Network]) -> list[IPv4Network]:
    if len(nets) == 0:
        return []
    ordered = sorted(nets)
    merged: list[IPv4Network] = []
    for net in ordered:
        if len(merged) > 0:
            last = merged[len(merged) - 1]
            if net.subnet_of(last):
                continue
            # Merge adjacent sibling blocks with equal prefixlen.
            if last.prefixlen == net.prefixlen and last.prefixlen > 0:
                parent_mask = _v4_mask_from_prefix(last.prefixlen - 1)
                if (last._base & parent_mask) == (net._base & parent_mask):
                    merged[len(merged) - 1] = IPv4Network(
                        _format_v4(last._base & parent_mask) + "/" + str(last.prefixlen - 1)
                    )
                    # Cascade upward merges.
                    while len(merged) >= 2:
                        b = merged[len(merged) - 1]
                        a = merged[len(merged) - 2]
                        if a.prefixlen == b.prefixlen and a.prefixlen > 0:
                            pm = _v4_mask_from_prefix(a.prefixlen - 1)
                            if (a._base & pm) == (b._base & pm):
                                merged.pop()
                                merged[len(merged) - 1] = IPv4Network(
                                    _format_v4(a._base & pm) + "/" + str(a.prefixlen - 1)
                                )
                                continue
                        break
                    continue
        merged.append(net)
    return merged


def collapse_addresses_v6(nets: list[IPv6Network]) -> list[IPv6Network]:
    if len(nets) == 0:
        return []
    ordered = sorted(nets)
    merged: list[IPv6Network] = []
    for net in ordered:
        if len(merged) > 0:
            last = merged[len(merged) - 1]
            if net.subnet_of(last):
                continue
            if last.prefixlen == net.prefixlen and last.prefixlen > 0:
                parent_mask: big = _v6_mask_from_prefix(last.prefixlen - 1)
                if (last._base & parent_mask) == (net._base & parent_mask):
                    merged[len(merged) - 1] = IPv6Network(
                        _format_v6_compressed(last._base & parent_mask, "") + "/" + str(last.prefixlen - 1)
                    )
                    while len(merged) >= 2:
                        b = merged[len(merged) - 1]
                        a = merged[len(merged) - 2]
                        if a.prefixlen == b.prefixlen and a.prefixlen > 0:
                            pm: big = _v6_mask_from_prefix(a.prefixlen - 1)
                            if (a._base & pm) == (b._base & pm):
                                merged.pop()
                                merged[len(merged) - 1] = IPv6Network(
                                    _format_v6_compressed(a._base & pm, "") + "/" + str(a.prefixlen - 1)
                                )
                                continue
                        break
                    continue
        merged.append(net)
    return merged


def collapse_addresses(addresses: list[object]) -> list[object]:
    if len(addresses) == 0:
        return []
    first = addresses[0]
    if isinstance(first, IPv4Network):
        v4s: list[IPv4Network] = []
        for a in addresses:
            n4: IPv4Network = a
            v4s.append(n4)
        out4: list[object] = []
        for n in collapse_addresses_v4(v4s):
            out4.append(n)
        return out4
    v6s: list[IPv6Network] = []
    for a in addresses:
        n6: IPv6Network = a
        v6s.append(n6)
    out6: list[object] = []
    for n in collapse_addresses_v6(v6s):
        out6.append(n)
    return out6
