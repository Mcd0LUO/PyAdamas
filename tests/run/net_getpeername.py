# net.getpeername_host（0.784）：getpeername + inet_ntop 的对端 IPv4 查询。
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
