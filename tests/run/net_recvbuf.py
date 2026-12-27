# pyadamas: posix-only
# net read-buffer semantics (netio4): stream recv short read/EOF/wait_readable/SHUT_RD/
# non-blocking EAGAIN behavior must be byte-identical with and without the runtime read buffer (PYADAMAS_NET_RECVBUF=1/0).
import net

# 1) Short read: send 100B at once, recv(10) returns only 10B, the rest stays readable
a, b = net.socketpair()
net.send_all(a, b"x" * 100)
print(net.recv(b, 10) == b"x" * 10)
print(net.wait_readable(b, 0))          # 90B left readable (kernel queue or runtime buffer)
print(len(net.recv(b, 1000)))           # Drain the remaining 90B in one call
print(net.wait_readable(b, 0))          # Not readable after draining

# 2) EOF: after the peer SHUT_WR, recv returns empty bytes; repeated recv stays empty
net.shutdown(a, 1)
print(net.recv(b, 10))
print(net.recv(b, 10))
print(net.wait_readable(b, 0))          # EOF readable (read returns 0 immediately)
net.close(a)
net.close(b)

# 3) SHUT_RD: on Linux it only forbids further receives and does not discard already queued data -- the same batch in the buffer
#    must stay readable (only empty after drained), identical with the unbuffered path
a2, b2 = net.socketpair()
net.send_all(a2, b"y" * 100)
print(len(net.recv(b2, 10)))            # Consume 10B (the rest goes into the runtime buffer / kernel queue)
net.shutdown(b2, 0)
print(net.recv(b2, 100))                # Queued data still returned
print(net.recv(b2, 10))                 # Read empty after draining
net.close(a2)
net.close(b2)

# 4) Explicit non-blocking fd with no data: still raises BlockingIOError (not swallowed by the runtime buffer)
a3, b3 = net.socketpair()
net.set_nonblocking(b3, True)
try:
    net.recv(b3, 4)
    print("no raise")
except BlockingIOError:
    print("BlockingIOError")
net.close(a3)
net.close(b3)

print("recvbuf semantics ok")

# --- expect ---
# True
# True
# 90
# False
# b''
# b''
# True
# 10
# b'yyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyy'
# b''
# BlockingIOError
# recvbuf semantics ok
