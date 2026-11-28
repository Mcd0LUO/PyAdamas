# net × vthread（0.735）：go 出来的 vthread 在阻塞 socket 上收发时协作让出
# 单个 socketpair 两端分别由两个 vthread 持有：server 先 recv（无数据→让出），
# client 后 send → server 醒来；再反向回 pong。若 net 不让出，这里会死锁。
import net

def server(a: int) -> None:
    data = net.recv(a, 4)
    print("server got", len(data))
    net.send_all(a, b"pong")
    net.close(a)

def client(b: int) -> None:
    net.send_all(b, b"ping")
    reply = net.recv(b, 4)
    print("client got", len(reply))
    net.close(b)

a, b = net.socketpair()
h1 = go server(a)
h2 = go client(b)
join(h1)
join(h2)

# 第二个回合：TCP loopback + accept 在 vthread 里等待
def accept_one(srv: int) -> None:
    c = net.accept(srv)
    msg = net.recv(c, 2)
    print("tcp got", len(msg))
    net.close(c)

def connect_one(port: int) -> None:
    c = net.socket()
    net.connect(c, "127.0.0.1", port)
    net.send_all(c, b"ok")
    net.close(c)

srv = net.socket()
net.bind(srv, "127.0.0.1", 0)
port = net.getsockname_port(srv)
net.listen(srv, 4)
h3 = go accept_one(srv)
h4 = go connect_one(port)
join(h3)
join(h4)
net.close(srv)
print("vt net ok")

# --- expect ---
# server got 4
# client got 4
# tcp got 2
# vt net ok
