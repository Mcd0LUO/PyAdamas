# M>1 parallel network IO regression (netio2): 8 socketpairs, two vthreads per pair ping-ponging.
#
# Background: the fd wait set was a global singleton, concurrently read/written by vthreads of each worker M
# (vt_poll_n++ lost updates; the array was rewritten during poll). With M=8, 8 pairs of ping-pong nearly always hung or smashed the stack,
# depending on scheduling order. Now that the wait set is private per M, this case produces identical stable output for M=1/3/8.
# Output is independent of M and scheduling order (only deterministic counts are printed).
import net

PAIRS = 8
ROUNDS = 50


def server(fd: int, n: int) -> None:
    for i in range(n):
        d = net.recv(fd, 8)
        net.send_all(fd, d)


def client(fd: int, n: int, buf: bytes) -> None:
    for i in range(n):
        net.send_all(fd, buf)
        d = net.recv(fd, 8)


conns = []
for i in range(PAIRS):
    ab = net.socketpair()
    conns.append([ab[0], ab[1]])

hs = []
for i in range(PAIRS):
    hs.append(go server(conns[i][1], ROUNDS))
    hs.append(go client(conns[i][0], ROUNDS, b"abcdefgh"))
for h in hs:
    join(h)
for i in range(PAIRS):
    net.close(conns[i][0])
    net.close(conns[i][1])
print("pairs", PAIRS, "rounds", ROUNDS, "ok", PAIRS * ROUNDS)

# --- expect ---
# pairs 8 rounds 50 ok 400
