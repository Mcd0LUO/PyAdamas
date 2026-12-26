# net UDP x vthread: two vthreads ping-pong over datagram sockets;
# recvfrom must yield when no data (otherwise deadlock).
import net

srv = net.socket_dgram()
net.bind(srv, "127.0.0.1", 0)
port = net.getsockname_port(srv)
cli = net.socket_dgram()
net.bind(cli, "127.0.0.1", 0)
cli_port = net.getsockname_port(cli)

def server() -> None:
    for _i in range(3):
        data, _h, _p = net.recvfrom(srv, 64)
        net.sendto(srv, data, "127.0.0.1", cli_port)
    print("server done")

def client() -> None:
    total = 0
    for i in range(3):
        net.sendto(cli, b"ping", "127.0.0.1", port)
        data, _h, _p = net.recvfrom(cli, 64)
        total += len(data)
    print("client total", total)

h1 = go server()
h2 = go client()
join(h1)
join(h2)
net.close(cli)
net.close(srv)
print("udp vthread ok")

# --- expect ---
# server done
# client total 12
# udp vthread ok
