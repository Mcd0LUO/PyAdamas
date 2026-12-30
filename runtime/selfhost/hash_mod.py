# Non-leaf self-hosted hash module replacing bootstrap/runtime_selfhost_hash.c.
cimport rt_abi as rt


def _fnv_bytes(data: ptr[u8], size: int) -> int:
    h = 1469598103934665603
    i = 0
    while i < size:
        h = (h ^ data[i]) * 1099511628211
        i += 1
    # Match runtime/selfhost/byte_hash.py: logical shifts on wrapping 64-bit products.
    h = (h ^ ((h >> 30) & 17179869183)) * -4658895280553007687
    h = (h ^ ((h >> 27) & 137438953471)) * -7723592293110705685
    h ^= (h >> 31) & 8589934591
    return h if h != 0 else 1


def pa_hash_value(kind: int, value: int) -> int:
    if kind != 1:
        return rt.dict_hash_value(kind, value)
    s: ptr[PaStr] = value
    ch: int = s.chash
    if ch != 0:
        return ch
    h: int = _fnv_bytes(s.data, s.len)
    hdr: ptr[PaRcHeader] = value - 32
    if hdr.rc != 0x80000000:
        s.chash = h
    return h
