# net UDP (0.747): datagram socket and sendto/recvfrom (C network library, go primitive compatible).
import net

srv = net.socket_dgram()
net.bind(srv, "127.0.0.1", 0)
port = net.getsockname_port(srv)

cli = net.socket_dgram()
net.bind(cli, "127.0.0.1", 0)
cli_port = net.getsockname_port(cli)

n = net.sendto(cli, b"hello", "127.0.0.1", port)
print("sent", n)

data, host, sport = net.recvfrom(srv, 64)
print("got", len(data), host, sport == cli_port)

net.sendto(cli, b"world", "127.0.0.1", port)
d2, _, _ = net.recvfrom(srv, 64)
print("got2", len(d2), d2[0] == ord('w'))

net.close(cli)
net.close(srv)
print("udp ok")

# --- expect ---
# sent 5
# got 5 127.0.0.1 True
# got2 5 True
# udp ok
