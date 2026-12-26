
def worker(ch, ack) -> None:
    x = ch.recv()
    ack.send(x)

def run(n: int) -> None:
    ch = make_chan(int, 0)
    ack = make_chan(int, n)
    for i in range(n):
        go worker(ch, ack)
    sleep(50)
    for i in range(n):
        ch.send(i)
    seen = [0] * n
    for i in range(n):
        v = ack.recv()
        seen[v] += 1
    errors = 0
    for i in range(n):
        if seen[i] != 1:
            errors += 1
    print(n, errors)

run(12000)

# --- expect ---
# 12000 0
