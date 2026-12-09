# bench_netio.py —— 并行网络 IO 基准（netio 轮）
#
# 口径：单个可执行文件按 NIO_KIND 选场景，参数全部走环境变量；
# 结果只打印确定性整数（总操作数 / 墙钟 ns / 逻辑字节数），由驱动脚本汇总。
#   pp     : P 个 socketpair，每对两 vthread ping-pong（TCP 语义，SOCK_STREAM）
#   stream : 1 对 socketpair，生产者连发 R 条 SIZE 字节，消费者收满（单向吞吐）
#   udp    : P 个 UDP 端口对，每对两 vthread ping-pong（recvfrom/sendto）
#   fanin  : W 个 vthread 各在一对里 recv，主线程一次性 send 全部后 join（唤醒路径）
#
# 计时都含 go/join 之外的调度骨架；不含输出与编译。
import net
import os
import time


def env_int(name: str, dflt: int) -> int:
    v = os.getenv(name)
    if v is None:
        return dflt
    return int(v)


def env_str(name: str, dflt: str) -> str:
    v = os.getenv(name)
    if v is None:
        return dflt
    return v


# ── 工作函数（模块级，vthread 入口）──
def pp_server(fd: int, rounds: int, size: int) -> None:
    for i in range(rounds):
        d = net.recv(fd, size)
        net.send_all(fd, d)


def pp_client(fd: int, rounds: int, size: int, buf: bytes) -> None:
    for i in range(rounds):
        net.send_all(fd, buf)
        d = net.recv(fd, size)


def stream_sender(fd: int, rounds: int, buf: bytes) -> None:
    for i in range(rounds):
        net.send_all(fd, buf)


def stream_recver(fd: int, rounds: int, size: int) -> None:
    total = 0
    want = rounds * size
    while total < want:
        d = net.recv(fd, size)
        if len(d) == 0:
            break
        total += len(d)


def udp_server(fd: int, rounds: int, size: int, port: int) -> None:
    for i in range(rounds):
        d, h, p = net.recvfrom(fd, size)
        net.sendto(fd, d, h, p)


def udp_client(fd: int, rounds: int, size: int, peername: str, port: int, buf: bytes) -> None:
    for i in range(rounds):
        net.sendto(fd, buf, peername, port)
        d, h, p = net.recvfrom(fd, size)


def fanin_worker(fd: int, size: int) -> None:
    d = net.recv(fd, size)


KIND = env_str("NIO_KIND", "pp")
PAIRS = env_int("NIO_PAIRS", 1)
ROUNDS = env_int("NIO_ROUNDS", 2000)
SIZE = env_int("NIO_SIZE", 8)
WORKERS = env_int("NIO_WORKERS", 16)

print("kind", KIND, "pairs", PAIRS, "rounds", ROUNDS, "size", SIZE, "workers", WORKERS)

if KIND == "pp":
    buf = b"x" * SIZE
    conns = []
    for i in range(PAIRS):
        ab = net.socketpair()
        conns.append([ab[0], ab[1]])
    t0 = time.perf_counter_ns()
    hs = []
    for i in range(PAIRS):
        hs.append(go pp_server(conns[i][1], ROUNDS, SIZE))
        hs.append(go pp_client(conns[i][0], ROUNDS, SIZE, buf))
    for h in hs:
        join(h)
    t1 = time.perf_counter_ns()
    for i in range(PAIRS):
        net.close(conns[i][0])
        net.close(conns[i][1])
    print("ops", PAIRS * ROUNDS)
    print("ns", t1 - t0)
elif KIND == "stream":
    buf = b"x" * SIZE
    ab = net.socketpair()
    t0 = time.perf_counter_ns()
    h1 = go stream_sender(ab[0], ROUNDS, buf)
    h2 = go stream_recver(ab[1], ROUNDS, SIZE)
    join(h1)
    join(h2)
    t1 = time.perf_counter_ns()
    net.close(ab[0])
    net.close(ab[1])
    print("ops", ROUNDS)
    print("bytes", ROUNDS * SIZE)
    print("ns", t1 - t0)
elif KIND == "udp":
    buf = b"x" * SIZE
    conns = []
    for i in range(PAIRS):
        srv = net.socket_dgram()
        net.bind(srv, "127.0.0.1", 0)
        sport = net.getsockname_port(srv)
        cli = net.socket_dgram()
        net.bind(cli, "127.0.0.1", 0)
        conns.append([srv, sport, cli])
    t0 = time.perf_counter_ns()
    hs = []
    for i in range(PAIRS):
        srv = conns[i][0]
        sport = conns[i][1]
        cli = conns[i][2]
        hs.append(go udp_server(srv, ROUNDS, SIZE, sport))
        hs.append(go udp_client(cli, ROUNDS, SIZE, "127.0.0.1", sport, buf))
    for h in hs:
        join(h)
    t1 = time.perf_counter_ns()
    for i in range(PAIRS):
        net.close(conns[i][0])
        net.close(conns[i][2])
    print("ops", PAIRS * ROUNDS)
    print("ns", t1 - t0)
elif KIND == "fanin":
    buf = b"x" * SIZE
    conns = []
    for i in range(WORKERS):
        ab = net.socketpair()
        conns.append([ab[0], ab[1]])
    total = 0
    t0 = time.perf_counter_ns()
    for r in range(ROUNDS):
        hs = []
        for i in range(WORKERS):
            hs.append(go fanin_worker(conns[i][1], SIZE))
        sleep(1)
        s0 = time.perf_counter_ns()
        for i in range(WORKERS):
            net.send_all(conns[i][0], buf)
        for h in hs:
            join(h)
        s1 = time.perf_counter_ns()
        total += s1 - s0
    t1 = time.perf_counter_ns()
    for i in range(WORKERS):
        net.close(conns[i][0])
        net.close(conns[i][1])
    print("ops", ROUNDS * WORKERS)
    print("ns", total)
    print("wall_ns", t1 - t0)
else:
    print("unknown kind")
