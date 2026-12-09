# M>1 并行网络 IO 回归（netio2）：8 对 socketpair、每对两个 vthread ping-pong。
#
# 背景：0.952 的 fd 等待集是全局单例，却由各 worker M 的 vthread 并发读写
# （vt_poll_n++ 丢更新、poll 期间数组被改写）。M=8 下 pp 8 对几乎必挂死/踩栈，
# 取决于调度顺序时好时坏。等待集改按 M 私有后本用例在 M=1/3/8 输出一致且稳定。
# 输出与 M 数、调度顺序无关（只打印确定性的计数）。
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
