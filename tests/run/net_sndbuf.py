# pyadamas: posix-only
# net send-side cross-call coalescing semantics (netio7): with PYADAMAS_NET_SNDBUF on by default, consecutive send_all calls
# in a vthread coalesce into a per-fd private buffer; data must reach the kernel before vthread exit/suspend/
# close/shutdown/send/recv/wait, and behave byte-identically to the =0 old path.
import net

# 1) Normal vthread exit: small coalesced chunks are flushed by the exit hook (the peer reads everything after join)
def send3(a: int) -> None:
    net.send_all(a, b"abc")
    net.send_all(a, b"def")
    net.send_all(a, b"ghi")

a, b = net.socketpair()
h = go send3(a)
join(h)
print(net.recv(b, 100))
net.close(a)
net.close(b)

# 2) Flush best-effort before vthread suspend (sleep): a peer vthread blocked on data must get it
def sleeper(a: int) -> None:
    net.send_all(a, b"hello")
    sleep(5)
    net.send_all(a, b"world")
    net.close(a)

def reader(b: int) -> None:
    print(net.recv(b, 5), net.recv(b, 5))
    net.close(b)

a, b = net.socketpair()
h1 = go reader(b)
h2 = go sleeper(a)
join(h1)
join(h2)

# 3) Ordering: after send_all enters the buffer, a direct send on the same fd must flush the buffer first
def order(a: int) -> None:
    net.send_all(a, b"A" * 100)
    print(net.send(a, b"B" * 100))
    print(net.send(a, b"C" * 100))
    net.close(a)

a, b = net.socketpair()
h = go order(a)
join(h)
got = b""
while len(got) < 300:
    d = net.recv(b, 1000)
    if len(d) == 0:
        break
    got += d
print(len(got), got == b"A" * 100 + b"B" * 100 + b"C" * 100)
net.close(b)

# 4) Ping-pong: send_all into the buffer then recv on the same fd -- the recv entry/suspend hook must flush first
def pong(a: int) -> None:
    for i in range(50):
        net.recv(a, 8)
        net.send_all(a, b"12345678")
    net.close(a)

def ping(b: int) -> None:
    ok = 0
    for i in range(50):
        net.send_all(b, b"12345678")
        if net.recv(b, 8) == b"12345678":
            ok += 1
    print("pingpong", ok)
    net.close(b)

a, b = net.socketpair()
h1 = go pong(a)
h2 = go ping(b)
join(h1)
join(h2)

# 5) Flush before close: data from successful send_all must not be lost on close
def send_close(a: int) -> None:
    net.send_all(a, b"z" * 1000)
    net.close(a)

a, b = net.socketpair()
h = go send_close(a)
join(h)
n = 0
while True:
    d = net.recv(b, 2000)
    if len(d) == 0:
        break
    n += len(d)
print(n)
net.close(b)

# 6) Flush before shutdown(SHUT_WR): FIN must come after the data
def shutwr(a: int) -> None:
    net.send_all(a, b"q" * 100)
    net.shutdown(a, 1)
    sleep(1)
    net.close(a)

a, b = net.socketpair()
h = go shutwr(a)
join(h)
print(net.recv(b, 200), net.recv(b, 10))
net.close(b)

# 7) Large chunks take the direct path (> buffer limit), fully received across many sends
def big(a: int) -> None:
    net.send_all(a, b"m" * 100000)
    net.close(a)

a, b = net.socketpair()
h = go big(a)
join(h)
n = 0
while n < 100000:
    d = net.recv(b, 65536)
    if len(d) == 0:
        break
    n += len(d)
print(n)
net.close(b)

# 8) Explicit non-blocking fd: send_all's BlockingIOError semantics are not swallowed by the buffer (buffering only applies to blocking fds)
def nb_fill(a: int) -> None:
    net.set_nonblocking(a, True)
    chunk = b"x" * 65536
    hit = 0
    for i in range(64):
        try:
            net.send_all(a, chunk)
        except BlockingIOError:
            hit = 1
            break
    print("nb raise", hit)
    net.close(a)

a, b = net.socketpair()
h = go nb_fill(a)
join(h)
print(len(net.recv(b, 65536)))
net.close(b)

# 9) wait_writable/wait_readable entry flush: buffered data is pushed to the kernel first, so the wait is immediately ready
def waitflush(a: int) -> None:
    net.send_all(a, b"w" * 10)
    print(net.wait_writable(a, 0))
    net.close(a)

a, b = net.socketpair()
h = go waitflush(a)
join(h)
print(net.recv(b, 10))
net.close(b)

# 10) Cross-fd request/reply: send_all then immediately recv on another fd -- the entry flush must unblock the peer
def req(ab_c: int, cd_c: int) -> None:
    net.send_all(ab_c, b"RE")          # First item of the burst: direct send
    net.send_all(ab_c, b"Q")           # Second item: enters the send buffer (recv entry flush unblocks the peer)
    print(net.recv(cd_c, 3))
    net.close(ab_c)
    net.close(cd_c)

def srv(ab_s: int, cd_s: int) -> None:
    net.recv(ab_s, 3)
    net.send_all(cd_s, b"RSP")
    net.close(ab_s)
    net.close(cd_s)

ab = net.socketpair()
cd = net.socketpair()
h1 = go req(ab[0], cd[0])
h2 = go srv(ab[1], cd[1])
join(h1)
join(h2)
print("sndbuf ok")

# --- expect ---
# b'abcdefghi'
# b'hello' b'world'
# 100
# 100
# 300 True
# pingpong 50
# 1000
# b'qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq' b''
# 100000
# nb raise 1
# 8192
# True
# b'wwwwwwwwww'
# b'RSP'
# sndbuf ok
