# RC temporary stack roots: an object under construction must stay alive on the temp stack during __init__ (deterministic version).
#
# 0.726 regression: 'form 1b' in src/opt/rc.cpp once treated any instruction between `temp(obj)` and `temp_take(obj)`
# that did not touch the temp stack as deletable, so
#   %obj = obj.new; temp(%obj); call.direct __init__(%obj); take(%obj)
# the temp was deleted. Below, __init__ creates 60000 small lists (~10MB tracked allocations)
# so a major GC is guaranteed inside __init__: before the fix, the constructing object was not on any root and got collected,
# dec after return was a UAF (rc=139); after the fix temp is kept, GC sees the root, and output is stable.
# Not dependent on network/GC threshold jitter (the old version needed 24k-32k requests to trigger major GC).

CRLF: str = chr(13) + chr(10)


class R:
    a: str

    def __init__(self, raw: str) -> None:
        rows: list[list[int]] = []
        k: int = 0
        while k < 60000:
            rows.append([k])
            k += 1
        lines: list[str] = raw.split(CRLF)
        if len(lines) > 0:
            parts: list[str] = lines[0].split(' ')
            if len(parts) >= 2:
                self.a = parts[1]
            else:
                self.a = raw
        else:
            self.a = raw


def dispatch(raw: str) -> str:
    if len(raw) == 0:
        return 'HTTP/1.1 400' + CRLF + CRLF
    o = R(raw)
    body: str = '{"ok":true}'
    resp: str = 'HTTP/1.1 200 OK' + CRLF + 'Content-Length: 11' + CRLF + CRLF + body
    return resp


def main() -> None:
    raw: str = 'GET /health HTTP/1.1' + CRLF + 'Host: 127.0.0.1' + CRLF + CRLF
    i: int = 0
    total: int = 0
    while i < 3:
        total += len(dispatch(raw))
        i += 1
    print(total)


main()

# --- expect ---
# 150
