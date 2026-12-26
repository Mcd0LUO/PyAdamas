# net x vthread event-driven poll set: multiple vthreads blocked on different fds
# main sleeps so all 8 workers enter recv and suspend (registered in the scheduler poll set),
# then sends one by one to wake them -- verifies multi-waiter / multi-event mixed wakeups.
import net

def worker(fd: int, out: list) -> None:
    data = net.recv(fd, 2)
    out.append(data)
    net.close(fd)

n = 8
pairs = []
outs = []
hs = []
for i in range(n):
    a, b = net.socketpair()
    pairs.append([a, b])
    outs.append([])
    hs.append(go worker(pairs[i][1], outs[i]))

# Yield and wait until all workers are blocked in recv (event-driven suspend, no CPU polling)
sleep(5)
for i in range(n):
    net.send_all(pairs[i][0], b"ok")
for h in hs:
    join(h)

ok = 0
for i in range(n):
    if outs[i] and outs[i][0] == b"ok":
        ok = ok + 1
    net.close(pairs[i][0])
print(ok)
print("poll stress ok")

# --- expect ---
# 8
# poll stress ok
