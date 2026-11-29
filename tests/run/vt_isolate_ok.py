# pyadamas: vt-isolate
# P2 隔离模式正例（0.860）：go 只传标量、channel 只传标量 → 编译通过且输出确定。
def spin(a: int, b: int) -> None:
    print(a + b)

h = go spin(2, 3)
join(h)

def producer(ch, n: int) -> None:
    s = 0
    for i in range(n):
        s += i
    ch.send(s)

ch = make_chan(int, 0)
h2 = go producer(ch, 10)
print(ch.recv())
join(h2)

# --- expect ---
# 5
# 45
