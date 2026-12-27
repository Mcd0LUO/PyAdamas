# net.wait_readable/wait_writable (0.824): decidable poll-wait behavior.
import net

srv = net.socket()
net.bind(srv, "127.0.0.1", 0)
port = net.getsockname_port(srv)
net.listen(srv, 4)

cli = net.socket()
net.connect(cli, "127.0.0.1", port)
peer = net.accept(srv)

net.set_nonblocking(cli, True)
print(net.wait_readable(cli, 50))
print(net.wait_writable(cli, 2000))
net.set_nonblocking(cli, False)

net.send_all(peer, b"hello")
print(net.wait_readable(cli, 2000))
print(net.recv(cli, 5))

net.close(peer)
net.close(cli)
net.close(srv)

# --- expect ---
# False
# True
# True
# b'hello'
