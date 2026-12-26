# net.getsockname_host: local IPv4 query via getsockname + inet_ntop.
import net

srv = net.socket()
net.bind(srv, "127.0.0.1", 0)
print(net.getsockname_host(srv))
net.listen(srv, 4)
port = net.getsockname_port(srv)

cli = net.socket()
net.connect(cli, "127.0.0.1", port)
print(net.getsockname_host(cli))
peer = net.accept(srv)
print(net.getsockname_host(peer))
net.close(peer)
net.close(cli)
net.close(srv)

# --- expect ---
# 127.0.0.1
# 127.0.0.1
# 127.0.0.1
