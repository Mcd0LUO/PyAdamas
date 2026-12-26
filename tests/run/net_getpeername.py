# net.getpeername_host: peer IPv4 query via getpeername + inet_ntop.
import net

srv = net.socket()
net.bind(srv, "127.0.0.1", 0)
port = net.getsockname_port(srv)
net.listen(srv, 4)

cli = net.socket()
net.connect(cli, "127.0.0.1", port)
peer = net.accept(srv)

print(net.getpeername_host(cli))
print(net.getpeername_host(peer))
net.close(peer)
net.close(cli)
net.close(srv)

# --- expect ---
# 127.0.0.1
# 127.0.0.1
