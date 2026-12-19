# RC 临时栈根：构造中的对象必须在 __init__ 期间由临时栈保活（确定性版）。
#
# 0.726 回归：cpp-final:src/opt/rc.cpp 的「形态 1b」曾把 `temp(obj)` 与 `temp_take(obj)` 之间只要
# 「不碰临时栈」的指令都当成可删除，于是
#   %obj = obj.new; temp(%obj); call.direct __init__(%obj); take(%obj)
# 的 temp 被删掉。下面让 __init__ 里制造 60000 个小 list（约 10MB tracked 分配），
# 保证 major GC 一定在 __init__ 内部触发：修复前构造期对象不在任何根上，会被回收，
# 返回后 dec 就是 UAF（rc=139）；修复后 temp 保留，GC 看到根，输出稳定。
# 不依赖网络/GC 阈值抖动（旧版靠 2.4–3.2 万次请求凑出 major GC）。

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
