# net_mt_stream.py -- data integrity of M>1 send aggregation (per-vthread private buffer):
# streaming sender calls send_all repeatedly, receiver must get every record complete, ordered, and correct;
# covers "flush when aggregation full", "flush before vthread exit", "flush before close" paths.
# Complements net_sndbuf.py (semantics/boundaries): this stresses batch correctness under throughput.
# Review note: the recorded "deterministic hang at M=3/8" was not a runtime defect but an ordering
# error in section 3: join(sender) before recv. sender must write 100KB into the socketpair,
# while main waits on join and nobody reads -> kernel send buffer (wmem_default=208KB, skb accounting
# ~94 records at 1000B each) fills, sender blocks in VT_WAIT_FD/POLLOUT, main blocks
# in VT_WAIT_JOIN, mutual wait = test self-deadlock. Just recv to EOF before join;
# M>1 send aggregation only masked it because a single send is larger and skb overhead lower (disabling
# PYADAMAS_NET_SNDBUF=0 or on the runtime it reproduces). See
# historical design notes.
import net

# 1) 4KB alternating content: crosses aggregation buffer boundary (256KB buffer fills every 64 records)
def sender(fd: int, n: int) -> None:
    pa = b"a" * 4096
    pb = b"b" * 4096
    for i in range(n):
        if i % 2 == 0:
            net.send_all(fd, pa)
        else:
            net.send_all(fd, pb)
    net.close(fd)


def recver(fd: int, n: int) -> None:
    pa = b"a" * 4096
    pb = b"b" * 4096
    ok = 0
    bad = 0
    for i in range(n):
        buf = b""
        while len(buf) < 4096:
            d = net.recv(fd, 4096 - len(buf))
            if len(d) == 0:
                break
            buf += d
        want = pa if i % 2 == 0 else pb
        if buf == want:
            ok += 1
        else:
            bad += 1
    print("stream ok", ok, "bad", bad)
    net.close(fd)


a, b = net.socketpair()
h1 = go sender(a, 300)
h2 = go recver(b, 300)
join(h1)
join(h2)

# 2) Variable-length short message burst: replay by boundary after aggregation, no loss or mixing
def sender2(fd: int) -> None:
    for i in range(300):
        n = 1 + (i * 7) % 200
        net.send_all(fd, b"c" * n)
    net.close(fd)


def recver2(fd: int) -> None:
    want = 0
    for i in range(300):
        want += 1 + (i * 7) % 200
    got = 0
    while got < want:
        d = net.recv(fd, 8192)
        if len(d) == 0:
            break
        got += len(d)
    print("small total", got, "want", want)
    net.close(fd)


a, b = net.socketpair()
h1 = go sender2(a)
h2 = go recver2(b)
join(h1)
join(h2)

# 3) Continuous send then immediate close: blocking flush before exit/close guarantees all data + EOF
def sender3(fd: int) -> None:
    for i in range(100):
        net.send_all(fd, b"d" * 1000)
    net.close(fd)


a, b = net.socketpair()
h = go sender3(a)
# Must read to EOF before join: sender's 100KB exceeds socketpair kernel send buffer capacity,
# if main does not read, sender waits forever on POLLOUT while join waits for sender to finish -> deadlock.
n = 0
while True:
    d = net.recv(b, 65536)
    if len(d) == 0:
        break
    n += len(d)
print("close flush", n)
join(h)
net.close(b)

# --- expect ---
# stream ok 300 bad 0
# small total 29450 want 29450
# close flush 100000
