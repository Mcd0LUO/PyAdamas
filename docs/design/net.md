# Network Library

`net` is PyAdamas's C network library: a small set of blocking socket calls implemented in `runtime/rt_net.c`, declared in `stdlib/sigs/net.pysig`, and wired through the same declarative native-module boundary as `os` and `file`. Two constraints shape the design: a socket is a plain `int` file descriptor (no new heap object, no RC/GC/pool changes), and blocking socket calls inside `go` vthreads wait on fd readiness through the vthread scheduler instead of blocking the OS thread, so other vthreads keep running.

Related docs: [runtime.md](runtime.md) for the runtime object model and RC/GC, [vthread.md](vthread.md) for the vthread primitive and scheduler, [mn-concurrency.md](mn-concurrency.md) for M:N execution and per-M heaps, [../reference/language.md](../reference/language.md) for the `go`/`join` language surface, and [../reference/targets.md](../reference/targets.md) for the platform matrix.

## Goals and Boundaries

- **C implementation** (`runtime/rt_net.c`) on the runtime function (RTFN) boundary, isomorphic with `os` and `file`.
- **No new heap objects**: a socket is an `int` fd (created with CLOEXEC), so RC, GC and pools are untouched.
- **`go` primitive compatibility**: inside a vthread, blocking `accept`/`connect`/`recv`/`send`/`send_all`/`recvfrom`/`sendto` calls wait for fd readiness and yield to the scheduler; other vthreads on the same OS thread (M) keep running. With M>1 the fd wait set is per-M and only that M's scheduler parks.
- **Non-blocking semantics are not hidden**: after `set_nonblocking(True)` the calls keep Python semantics and raise `BlockingIOError`; the runtime never waits on the user's behalf.
- **Unified suspension point**: `wait_readable` / `wait_writable` are the single fd-wait interface for the scheduler (same semantics as `asyncio.wait_readable` / `wait_writable`) and the intended contact point for M:N/async integration.
- **Scope**: IPv4 only (`AF_INET`); TCP stream sockets, Unix-domain `socketpair`, UDP datagrams, blocking DNS resolution, int-valued socket options, and host/peer name helpers. IPv6 is not wired yet.

## API

All 24 functions are declared in `stdlib/sigs/net.pysig`. The v1 core is the 15-function stream API; the remaining functions add datagrams, DNS, socket options and address-name helpers on the same fd semantics.

### Stream (TCP) API (v1 core, 15 functions)

| Function | Signature | Notes |
|---|---|---|
| `socket()` | `-> int` | New IPv4 TCP socket, returns fd |
| `socketpair()` | `-> tuple[int, int]` | Unix-domain full-duplex pair (tests / in-process communication) |
| `bind(fd, host, port)` | `(int, str, int) -> None` | `host` is an IPv4 literal; `port=0` lets the kernel choose |
| `listen(fd, backlog=128)` | `(int, int) -> None` | |
| `accept(fd)` | `(int) -> int` | Returns the connected fd |
| `connect(fd, host, port)` | `(int, str, int) -> None` | Inside a vthread: non-blocking connect + writable wait |
| `send(fd, data)` | `(int, bytes) -> int` | Single send |
| `send_all(fd, data)` | `(int, bytes) -> int` | Loop until all bytes are sent |
| `recv(fd, n)` | `(int, int) -> bytes` | `n<=0` returns empty `bytes` |
| `close(fd)` | `(int) -> None` | |
| `shutdown(fd, how)` | `(int, int) -> None` | `how`: 0 = `SHUT_RD`, 1 = `SHUT_WR`, 2 = `SHUT_RDWR` |
| `set_nonblocking(fd, on)` | `(int, bool) -> None` | Once on, `recv`/`send` raise `BlockingIOError` |
| `getsockname_port(fd)` | `(int) -> int` | Bound/accepted port. No generic `getsockname`: v1 only needs the port, avoiding the mixed-element tuple construction that was not available when the API was frozen |
| `wait_readable(fd, timeout_ms=-1)` | `(int, int) -> bool` | Yields in a vthread; main thread degenerates to `poll` |
| `wait_writable(fd, timeout_ms=-1)` | `(int, int) -> bool` | Same |

### Datagram (UDP) API

| Function | Signature | Notes |
|---|---|---|
| `socket_dgram()` | `-> int` | `SOCK_DGRAM` fd (IPv4) |
| `sendto(fd, data, host, port)` | `(int, bytes, str, int) -> int` | Single datagram send, returns byte count |
| `recvfrom(fd, n)` | `(int, int) -> tuple[bytes, str, int]` | Returns `(bytes, host, port)`; inside a vthread with no data it yields via `pa_vt_wait_fd(POLLIN)`. The 3-tuple is built directly (one allocation, inline elements) |

### DNS and Host Names

| Function | Signature | Notes |
|---|---|---|
| `resolve(host)` | `(str) -> str` | `getaddrinfo(AF_INET)` to dotted IPv4; failure raises `OSError` |
| `gethostname()` | `-> str` | `gethostname(2)` wrapper (256-byte buffer, NUL fallback, failure raises `OSError`) |
| `getpeername_host(fd)` | `(int) -> str` | `getpeername(2)` + `inet_ntop(AF_INET)`, peer IPv4 string |
| `getsockname_host(fd)` | `(int) -> str` | `getsockname(2)` + `inet_ntop(AF_INET)`, local IPv4 string |

### Socket Options

| Function | Signature | Notes |
|---|---|---|
| `setsockopt_int(fd, level, name, value)` | `(int, int, int, int) -> None` | Int-valued options; `level`/`name` pass through (`SOL_SOCKET`/`SO_*`, `IPPROTO_TCP`/`TCP_*`, ...) |
| `getsockopt_int(fd, level, name)` | `(int, int, int) -> int` | Same, read side |

### Error Mapping

OS errors are raised as Python exceptions with message `"<function>: <strerror>"` (for example `recv: Connection reset by peer`; the function name is the net call such as `recv`, `send`, `connect`, `socket`). POSIX mapping:

| errno | Exception |
|---|---|
| `EAGAIN` | `BlockingIOError` |
| `ETIMEDOUT` | `TimeoutError` |
| `ECONNREFUSED`, `ECONNRESET`, `EPIPE` | `ConnectionError` |
| anything else | `OSError` |

Resolution failures (`getaddrinfo`) raise `OSError` with `"<function>: <gai_strerror>"`. Windows maps the Winsock equivalents: `WSAEWOULDBLOCK` -> `BlockingIOError`, `WSAETIMEDOUT` -> `TimeoutError`, `WSAECONNREFUSED`/`WSAECONNRESET`/`WSAECONNABORTED`/`WSAESHUTDOWN` -> `ConnectionError`.

## Integration and Linking

The module uses the declarative native-module path; no per-module hard-coded lowering branch is needed:

1. `stdlib/sigs/net.pysig` declares the functions. Native module member tables are generated/loaded from `stdlib/sigs/*.pysig`, so type checking, `from net import ...` and symbol inference work automatically.
2. `src/lower/native.py` (`MOD_FUNCS`) maps each `net.<name>` to `pa_net_<name>` with parameter types, return type and defaults; all arguments are machine words or pointers (no floats). Tuple-returning functions (`socketpair`, `recvfrom`) use dedicated tuple-construction rows.
3. `runtime/rt_net.c` implements `pa_net_<name>` and is listed in `PYADAMAS_RT_PARTS` in `CMakeLists.txt`.
4. Call sites are lowered by the generic native-module table; `net` needs no special import or lowering path.

## `go` Compatibility and Vthread Interaction

```python
import net
def server(a: int) -> None:
    data = net.recv(a, 4)      # in a vthread: no data -> yields, does not block the M
    net.send_all(a, b"pong")
def client(b: int) -> None:
    net.send_all(b, b"ping")
    print(net.recv(b, 4) == b"pong")
a, b = net.socketpair()
h1 = go server(a)
h2 = go client(b)
join(h1); join(h2)
```

- **Detection**: `pa_vt_active()` (`runtime/rt_vthread.c`) reports whether the caller has a vthread context. Programs that never use `go`/`join`/`sleep` have no vthread current, so calls go straight to blocking syscalls; behavior and performance are unchanged.
- **Wait mechanism**: unlimited waits inside a vthread register the fd in the per-M scheduler poll set (`pa_vt_wait_fd`); a readiness event wakes the owning vthread directly. When the caller just observed `EAGAIN`, `pa_vt_wait_fd_nowait` registers without a `poll(0)` precheck. If the per-M wait set is full (`VT_POLL_MAX` = 1024), waiting falls back to 1 ms polling (`pa_vt_sleep(1)`).
- **Finite timeouts**: `wait_readable`/`wait_writable` with `timeout_ms >= 0` still poll in 1 ms steps (`poll(0)` + `pa_vt_sleep(1)` until the deadline); the event-driven timeout path is left to the M:N/async loop.
- **Stack and GC safety**: while suspended, the C frame holds only scalars (fd, events, sizes), so the GC's frame-chain scan can skip it safely; no heap reference is held across a suspension point. `recv`/`recvfrom` release the target string (`pa_rc_dec`) before suspending on `EAGAIN`.
- **Connect**: inside a vthread on a blocking fd, `connect` temporarily sets `O_NONBLOCK`, waits for writability, checks `SO_ERROR`, then restores the flags.
- **Limits**: IPv6 is not wired (`net_resolve4` is fixed to `AF_INET`); finite-timeout waits poll; no `select`/chan+fd multi-wait; see Known Gaps.

## Runtime I/O Architecture

### M:N model and shared state

- M (OS threads) is selected by `PYADAMAS_VT_M` (default 1, range 1..8). M>1 requires per-M heaps (`PYADAMAS_HEAP_PER_M=0` is rejected with a panic). There is no GIL: M>1 is per-M heaps plus lock-free/atomic cross-M coordination; the old GIL mode and its switches (`PYADAMAS_VT_NO_GIL`, `PYADAMAS_VT_SPIN_GIL`) no longer exist.
- A vthread is pinned to its home M and does not migrate. Each M owns its fd wait set (`PaVtM.poll_fds`/`poll_vts`/`poll_n`) and its run queue with a private `q_lock`/`q_cond`; `rq_push` signals only the home M. Global paths (join, quiet handshake, shutdown) still use the global `vt_q_lock` and broadcast on exit.
- With M>1 active, atomic RC is enabled (`pa_rc_atomic_enabled`), and generated code performs a dynamic atomic dispatch before inlined inc/dec on operands statically typed `vthread`/`chan` (the only heap objects allowed to be shared across M). See [mn-concurrency.md](mn-concurrency.md) and [vthread.md](vthread.md).
- ASan builds force M=1 (the `__SANITIZE_ADDRESS__` branch in `runtime/rt_vthread.c`); M>1-only paths are covered by stability and functional matrices, not ASan.

### Fast I/O path (`PYADAMAS_NET_FASTIO`, default on)

Without it, a ready I/O costs 3 syscalls (`fcntl(F_GETFL)` to check user non-blocking, `poll(0)` probe, then the syscall). The fast path:

1. Try the I/O first with `MSG_DONTWAIT` on `send`/`send_all`/`recv`/`recvfrom`; the ready path is one syscall. Only on `EAGAIN` check user semantics: explicit non-blocking raises `BlockingIOError`, otherwise wait for readiness and retry. `MSG_DONTWAIT` is per-call and never changes the fd's `O_NONBLOCK`. `accept` has no per-call flag, so it uses `poll(0)` + `accept4(SOCK_CLOEXEC)`.
2. Scheduler wait-set zero precheck: `pa_vt_wait_fd_nowait()` registers directly when the caller just got `EAGAIN`.
3. O_NONBLOCK bookkeeping: `net` is the only owner that creates/closes fds and changes the flag via `set_nonblocking`, so it tracks the flag in a 4096-entry table (`_Atomic unsigned char`, relaxed) updated on create/close/`set_nonblocking`; the `EAGAIN` path does no `fcntl`. Foreign fds (from `os.open`/`os.dup`) are not cached and still use `fcntl`.
4. `recv`/`recvfrom` receive directly into the target string (`str_alloc_raw(n)`, then receive into `s->data`), avoiding `malloc + memcpy + free`. On `EAGAIN` the string is released before suspending.
5. Numeric host fast path: `net_resolve4()` tries `inet_pton` first and skips `getaddrinfo` for dotted literals; non-numeric hosts fall through unchanged.
6. `socket`/`socketpair`/`socket_dgram` use `SOCK_CLOEXEC`; `accept` uses `accept4`, saving two fcntls per fd.
7. `PYADAMAS_NET_FASTIO=0` falls back bit-for-bit to the old path.

Known edge: if a net fd is closed through another API (for example `os.close`) and the fd number is reused by an external fd, the non-blocking bookkeeping may be stale; `PYADAMAS_NET_FASTIO=0` disables the whole fast path.

### Stream receive buffer (`PYADAMAS_NET_RECVBUF`, default on)

Stream bytes have no message boundaries; without buffering every `recv(n)` is one `recv(2)` syscall. Each net-owned stream fd gets a private read buffer (`NetRbuf`, lazily allocated, freed on `close`):

- **Growth**: starts at 8 KB, doubles only after a read fills the buffer; cap 64 KB for M=1 and 256 KB when M>1 (the M>1 cap also requires `PYADAMAS_NET_SNDBUF` on). Cold connections use 8 KB; only streaming batch readers grow to the cap. At the 64 KB cap, one read fetches 16 x 4 KB, 1024 x 64 B, or 8192 x 8 B messages.
- **Scope**: only net-owned stream fds (`socket`/`socketpair`/`accept` are recorded as stream, `socket_dgram` as dgram; foreign fds are never buffered). UDP datagrams keep message boundaries and are never coalesced.
- **Semantics**: `recv(n)` still returns at most `n` bytes (short reads are legal); an empty buffer does one read of `min(cap, queued)` bytes, so an undersized read matches the unbuffered path; EOF (read returns 0) latches an eof flag and later `recv` returns empty `bytes` immediately; explicit non-blocking fds still raise `BlockingIOError` on no data.
- **`wait_readable(POLLIN)`** checks the buffer first: buffered bytes or EOF return `True` without a syscall.
- **`shutdown(SHUT_RD/SHUT_RDWR)`** does not clear the buffer: Linux only forbids further receives and does not drop already queued data, so `net_recv` drains the buffer before returning empty, byte-identical to the unbuffered path.
- **Concurrency (M>1)**: per-fd private lock (`NetRbuf`); different fds never contend, and multiple readers on one fd serialize like the kernel receive queue. Critical sections only touch the buffer and copy; `EAGAIN` always unlocks before suspending. The buffer is raw `malloc` memory (not an RC heap object), so GC scan semantics are unchanged.
- **Lock implementation** (`PYADAMAS_NET_RBSPIN`, default on): for M>1 the lock is a spinlock (atomic exchange; on contention pause 64 times, then `sched_yield`). The critical section is at most one `MSG_DONTWAIT` recv plus a small copy and contains no vthread yield point, so a lock holder on the same M cannot be preempted by another vthread. `=0` falls back to `pthread_mutex`. M=1 is single-threaded and lock-free.
- **Edges** (bufio-style, documented): mixing `net.recv` with `os.read`/`net.recvfrom` on the same fd hides buffered bytes from the latter; `net.close` racing another vthread reading the same fd is the same "fd number reuse after close" class noted above; `PYADAMAS_NET_RECVBUF=0` falls back completely.

### Stream send aggregation (`PYADAMAS_NET_SNDBUF`, default on)

Aggregates consecutive `send_all` calls into a private buffer, amortizing `send(2)` to roughly once per buffer cap.

- **Enablement**: only inside a vthread, only for net-owned blocking stream fds; never UDP, foreign fds, or explicit non-blocking fds (those must preserve per-call `BlockingIOError`).
- **Ownership**: M=1 uses a per-fd buffer (8 KB start, doubles when a flush empties a full buffer, cap 64 KB, no locks). M>1 uses a per-vthread private buffer (`NetSv`, bound to one fd; 8 KB start, cap 256 KB, lock-free because a vthread is pinned to its home M and runs in one place at a time; the M>1 read-buffer cap is raised to 256 KB alongside it). The bytes-in-userspace starvation concern does not apply to the per-vthread design: bytes only accumulate while the producing vthread keeps running, the buffer flushes when full, and the vthread flushes before blocking or exiting; once it yields, data has been pushed to (or at least attempted into) the kernel. Switching the bound fd flushes the previous fd first to preserve ordering.
- **Burst detection**: the first `send_all` always sends directly (low-latency ping-pong is unchanged); only when the previous operation on the same fd was also `send_all` does data enter the buffer. Any other net operation on the fd (`recv`/`send`/`wait`/`close`/`shutdown`/`set_nonblocking`, ...) ends the burst.
- **Append and flush**: partial sends advance an `off` cursor instead of memmoving per chunk (only a prefix move when appending and the tail does not fit). Flush points (data must reach the kernel before blocking/close/exit at the latest): buffer full; direct send path / `close` / `shutdown` / `set_nonblocking` (flush before changing state); entry to `recv`/`recvfrom`/`wait_readable`/`wait_writable` (best-effort one non-blocking attempt, since buffered bytes may be the precondition for the peer's reply); vthread about to block (`pa_net_sbuf_on_vt_block`, best effort) and vthread exit (`pa_net_sbuf_on_vt_exit`, blocking flush; the noraise variant is used on unwind paths where no handler remains); abandoned vthreads flush best-effort and free the buffer in `vt_abandon`/`vt_destroy` (`PaVt.net_sbuf` slot).
- **Errors**: an error that appears only during a later flush (`EPIPE`/`ECONNRESET`) is raised as the same `OSError` subclass on the next net call/suspend/close/exit; `close` flushes first.
- **Edges**: mixing `net.send_all` with `os.write` on the same fd hides buffered bytes from `os.write`; concurrent `send_all` from multiple vthreads on one fd degrades ordering to chunk granularity (order holds within a chunk, same class as concurrent kernel sends); single-writer order is unchanged. Both M=1 and M>1 paths are disabled with `PYADAMAS_NET_SNDBUF=0`.

### M>1 receive heuristics

All of these are M>1 only, default on, and `=0` restores the previous path bit-for-bit; M=1 never enters them.

- **`PYADAMAS_NET_WAITFIRST`**: a per-fd hint records "the last recv arrived with an empty read buffer". While the hint is set, the next `recv`/`recvfrom` first registers in the scheduler poll set, waits for readiness, then reads, saving one guaranteed-`EAGAIN` recv (3 -> 2 syscalls). Every 8 calls a direct-read probe recalibrates the hint. Enabled only while the read buffer cap is still 8 KB (one-message-per-read shape); fds whose cap has grown already amortize syscalls and regressed under wait-first. Correctness: the buffer-empty check happens under the same lock before unlocking to wait (waiting while buffered data exists can hang forever because the kernel queue may be empty).
- **`PYADAMAS_NET_BLOCKRECV`**: folds `EAGAIN` + suspend + retry into one blocking recv with `SO_RCVTIMEO` = 250 us (the kernel wakes the vthread; 3 -> 1 syscall). Preconditions: net-owned blocking stream fd, read buffer never filled (cap still 8 KB), buffer empty and not EOF, hint set, and `pa_vt_block_recv_ok()`: M>1, no timers on this M, no other fd waiters (`poll_n == 0`), no queued vthreads on this M, no GC preempt/quiet request, short waits dominate (`wake_short >= 8` and `wake_short > wake_long`), and not in backoff. On timeout (250 us with no data) it backs off 5 ms and falls back to normal waiting. The maximum delay imposed on cross-M enqueue/GC ack is 250 us. `poll_n == 0` is a correctness requirement: folding while another fd waiter exists on the same M starves that waiter (it is not in the scheduler while blocked).
- **`PYADAMAS_NET_SPINREAD`**: during M>1 idle spin, when all fd waiters on this M are POLLIN wait-first waiters and `poll_n <= 2`, spin probes with a `MSG_DONTWAIT` recv directly into the waiter's read buffer (owner token registered at wait-first suspend via `pa_vt_current_token()`, cleared on resume/close/rbuf destroy). A successful recv doubles as the readiness probe and skips `poll(0)`; if all probes return `EAGAIN`, the round skips `poll(0)` too. Mixed wait sets (POLLOUT, non-net fd, not wait-first) or `poll_n > 2` fall back to the `poll(0)` spin. The owner token is a single slot: with multiple readers on one fd the last registrant owns it and others fall back to `poll(0)`.
- **`PYADAMAS_NET_RECVFAST`**: (a) fold eligibility is skipped with a lock-free peek at the buffer cap before calling the cross-TU `pa_vt_block_recv_ok` (the authoritative cap check is still rechecked under the lock in `net_blockrecv_fold`); (b) the wait-first empty-buffer probe is merged into the main recv lock critical section, saving a lock/unlock pair when the buffer has data. Batch fds with `cap > 8 KB` only do wait-first on the first round of a call.

### Idle spin (`PYADAMAS_VT_SPIN`, `PYADAMAS_VT_SPIN_ADAPT`, `PYADAMAS_VT_SPIN_HIT`)

M>1 only (M=1 never takes this path). When an M would block in `poll()` after running user code recently (within 400 us) and has fd waiters, it first spins on its own wait set with `poll(0)` (24 pause instructions between probes) for a bounded budget, then sleeps if nothing is ready.

- **Base budget**: `PYADAMAS_VT_SPIN` (default 25 us; `0` disables, `N` sets base us 0..10000).
- **Adaptive budget** (`PYADAMAS_VT_SPIN_ADAPT`, default on): a hit doubles the next budget up to 200 us; a full miss halves it back toward the base. `=0` restores the fixed budget.
- **Post-hit keep window** (`PYADAMAS_VT_SPIN_HIT`, default on): for 200 us after a hit, ignore the "long waits dominate" gate so a burst of handshakes stays in user space; `=0` restores the old gate.
- **Three self-tuning gates** to avoid burning CPU: (1) wakeup-cost EMA: if recent short-wait `poll` latency is under 12 us, sleeping is cheap and spin is skipped; (2) short/long wait ratio: only spin when short waits (< 200 us) dominate, unless inside the post-hit window; (3) exponential backoff: after a full missed budget, the next spin is delayed 25 us -> 50 us -> ... -> 1 ms, reset on a hit.
- `vt_nm <= 1` never calls `vt_spin_idle`; ASan forces M=1, so the spin path is not covered by ASan.

## Configuration Switches

Environment variables read by the runtime. Defaults are on unless stated; `=0` disables the optimization and restores the previous behavior. The net optimization switches apply to the POSIX implementation; on Windows the Winsock2 path runs without the read/send buffers and M>1 receive heuristics (the send-coalescing and spin-prefill hooks are no-op stubs).

| Variable | Default | Effect |
|---|---|---|
| `PYADAMAS_NET_FASTIO` | on | `MSG_DONTWAIT`-first I/O, zero-precheck wait registration, non-blocking bookkeeping table, direct-into-string recv, numeric host fast path, CLOEXEC |
| `PYADAMAS_NET_RECVBUF` | on | Per-fd stream read buffer (8 KB -> 64 KB M=1, 256 KB M>1) |
| `PYADAMAS_NET_SNDBUF` | on | Stream send aggregation (per-fd 64 KB M=1, per-vthread 256 KB M>1) and M>1 read-buffer cap 256 KB |
| `PYADAMAS_NET_RBSPIN` | on | M>1 per-fd read-buffer lock: spinlock instead of `pthread_mutex` |
| `PYADAMAS_NET_WAITFIRST` | on | M>1 wait-before-read when the last recv found an empty buffer |
| `PYADAMAS_NET_BLOCKRECV` | on | M>1 folded blocking recv with `SO_RCVTIMEO` 250 us |
| `PYADAMAS_NET_SPINREAD` | on | M>1 idle-spin prefill recv instead of `poll(0)` for wait-first waiters |
| `PYADAMAS_NET_RECVFAST` | on | M>1 recv fast path: cap peek before fold check; wait-first probe merged into main lock |
| `PYADAMAS_VT_SPIN` | 25 us | M>1 idle-spin base budget (`0` off, `N` us) |
| `PYADAMAS_VT_SPIN_ADAPT` | on | M>1 adaptive spin budget (base..200 us) |
| `PYADAMAS_VT_SPIN_HIT` | on | M>1 200 us post-hit keep window |
| `PYADAMAS_VT_M` | 1 | Number of OS threads M (1..8); M>1 requires per-M heap |

Related vthread-runtime switches: `PYADAMAS_HEAP_PER_M` (per-M heap mode; `=0` is incompatible with M>1), `PYADAMAS_VT_ISOLATE`, `PYADAMAS_VT_STACK_KB`, `PYADAMAS_VT_NOPOOL`, `PYADAMAS_VT_TRACE`, `PYADAMAS_VT_RQCHECK`, `PYADAMAS_VT_GC_PREEMPT`. Removed with the GIL: `PYADAMAS_VT_NO_GIL`, `PYADAMAS_VT_SPIN_GIL`.

## Platform Support

- **Linux/POSIX**: full implementation and all fast paths. Uses `poll`, `accept4`/`SOCK_CLOEXEC`, `MSG_DONTWAIT`, `MSG_NOSIGNAL`, `SO_RCVTIMEO`.
- **Windows (Win64)**: a Winsock2 implementation with the same signatures and semantics (the `_WIN32` branch of `runtime/rt_net.c`): lazy Winsock loading through `ws2_lazy.h` (no static `WS2_32.dll` import), `socketpair` emulated with loopback TCP and `TCP_NODELAY`, blocking fds inside vthreads temporarily toggle `FIONBIO` and yield through `pa_vt_wait_fd_nowait` on `WSAEWOULDBLOCK`, explicit non-blocking fds raise `BlockingIOError`, and explicit non-blocking state is tracked in an SRW-lock-protected list because Winsock cannot query `FIONBIO` and has no `MSG_DONTWAIT`. Send aggregation, read buffering, fast I/O switches and spin prefill are POSIX-only; the Windows branch only provides no-op stubs for the send-coalescing and spin-prefill hooks. See [../reference/targets.md](../reference/targets.md).
- **ASan builds**: force M=1; see Testing.

## Testing and Benchmarks

### Regression tests

`tests/run/net_*.py` (16 cases, part of the O0/O2 gate corpus):

| Test | Coverage |
|---|---|
| `net_basic.py` | Core TCP socket lifecycle and send/recv |
| `net_vthread.py` | Blocking calls inside `go` vthreads |
| `net_mn_pp.py` | 8-pair ping-pong, M=1/3/8 byte-identical |
| `net_mt_stream.py` | M>1 stream across aggregation boundaries, variable-length messages, flush before close |
| `net_poll_stress.py` | Poll/wait stress |
| `net_wait.py` | Non-blocking client: 50 ms with no data -> `wait_readable` False, `wait_writable` True; after a peer write `wait_readable` True and `recv` returns data |
| `net_udp.py` | UDP sendto/recvfrom basics |
| `net_udp_vthread.py` | Two vthreads ping-pong, cooperative `recvfrom` wait |
| `net_udp_edge.py` | Timeout 0 no data -> `wait_readable` False; non-blocking empty `recvfrom` raises OSError; self-send loopback content/port match; invalid hostname `resolve` raises OSError |
| `net_resolve.py` | Localhost/literal resolution and resolve -> connect -> exchange chain |
| `net_sockopt.py` | `SO_REUSEADDR` set/get and immediate restart after close |
| `net_gethostname.py` | `gethostname()` |
| `net_getpeername.py` | TCP loopback both-endpoint peer lookup |
| `net_getsockname.py` | Local address on bind/connect/accept fds |
| `net_recvbuf.py` | Short reads, EOF, `wait_readable`, `SHUT_RD` keeps queued data, non-blocking `EAGAIN`; identical with `RECVBUF=1/0` |
| `net_sndbuf.py` | Flush on vthread exit/suspend, mixed `send_all`/`send` ordering, ping-pong, flush before close/shutdown, block larger than buffer, non-blocking `BlockingIOError`, wait-entry flush, cross-fd request/response |

### Benchmark gate and verification tools

`tools/netbench/` (netbench is not part of the native gate; run it manually or in dedicated rounds):

- `gate.py`: A/B benchmark gate. `build_rt.sh` relinks the baseline compiler's runtime objects and the worktree runtime into `rt_base.o`/`rt_new.o`; the baseline compiler compiles one unchanged `bench_netio.py` `.s` file that is linked against both runtime objects, so differences come only from runtime C. Alternating A/B order, core pinning (`--pin auto` or `--pin 40-47`), `--runs N` (default 3, use 7+ for decisions), median of per-round paired ratios `pair_x`; the main criterion fails when `pair_x < 1 - max-regress/100` (default 8%). Second criterion: M>=4 scaling `S(M) = T(M)/T(1)`; for each `(scenario, M>=4)` whose base scale is >= `--scale-min-base` (default 1.25x), require `S_new/S_base >= 1 - --scale-max-regress/100` (default 10%). The same-run baseline runtime is used by default (absolute scaling drifts with load), with optional `--scale-baseline <scaling.py --json>`. Failure recheck rounds (`--retry-rounds`, default 2) append `--runs` samples for over-threshold cells and rejudge. `--stability N` runs N repeats per scenario per M (failure = timeout/non-zero/missing fields; default allowed failure 1% for the known ~0.2% udp-8p M=8 exit flake); `--stability-only`; `--json` dumps raw rows including `scale_checks` and per-round `pairs`. `--scale-max-regress -1` disables the second criterion; it is skipped automatically when M=1 or no M>=4 is in `--ms`.
- `scaling.py`: M=1/2/4/8 absolute scaling baseline (wall clock + child CPU time).
- `stress.py`: M>1 stability matrix (`--iters`), wake latency p50/p99 (`--latency`), functional output consistency (`--functional`).
- `check_rt.sh`: links baseline-compiler `.s` against old/new `rt.o` and compares output byte-for-byte at M=1/3/8 without rebuilding the compiler.
- `ab.py`, `bench_netio.py`, `bench_netlat.py`: older A/B, throughput and ping-pong latency drivers.

Typical commands:

```bash
python3 tools/netbench/gate.py --runs 7 --ms 1,4,8
python3 tools/netbench/gate.py --only stream --ms 1
python3 tools/netbench/gate.py --stability 100 --stability-only --ms 1,3,8
python3 tools/netbench/stress.py --iters 20 --ms 2,4,8
python3 tools/netbench/check_rt.sh
```

Shared-machine caveat: wall-clock ratios drift with load (unmodified binaries can show 0.88x-1.24x across windows); paired per-round medians and recheck rounds are the decision basis, and CPU time (child user+sys) is the more conservative metric on loaded hosts.

### ASan

ASan instruments generated code only, and ASan builds force M=1, so M>1-only paths are not covered; those rely on `stress.py`/`gate.py --stability` plus `check_rt.sh`. When changing `runtime/rt_net.c` or `runtime/rt_vthread.c`, run the net/vthread ASan set on the lead side: `net_basic`, `net_vthread`, `net_mn_pp`, `net_udp`, `net_udp_vthread`, `net_udp_edge`, `net_wait`, `net_poll_stress`, `net_recvbuf`, `net_sndbuf`, `net_mt_stream`, `net_sockopt`, `net_getpeername`, `net_getsockname`, `net_resolve`, `net_gethostname`, plus vthread/mn cases (`vthread_green_threads`, `vthread_exit_drain`, `borrow_vthread_chan_skip`, `mn_stress`, `mn_container_workers`, `mn_threads`, `mn_isolate_*`); run with LeakSanitizer default for the per-fd read/write buffers (freed on `close`; the per-vthread send buffer is freed on exit, with `vt_abandon`/`vt_destroy` fallback).

## Measured Baseline

All numbers are from shared 48-core Linux containers with core pinning; `pair_x` is the median of per-round paired A/B ratios (>1 means candidate faster). Treat absolute wall-clock values as load-dependent; paired ratios and syscall counts are the stable findings.

### M=1

- **Syscalls** (`strace -c`, same `.s`, 20000-40000 messages): stream 8B/64B 40889 total (sendto 40143, recv 287) -> 3270 (sendto 3084, recv 9), -92%; stream 4KB 23357 -> 4249, -82%. Most new sendto calls are best-effort entry/suspend flushes retrying on `EAGAIN` (effective large flushes ~40).
- **CPU time** (child user+sys, paired median): stream-8B 4.38x, stream-64B 4.52x, stream-4KB 1.92x; pp/udp/fanin 0.99x-1.02x. Wall `pair_x` 10.70x / 12.05x / 2.12x (the baseline yields heavily when sends block, so the wall ratio exceeds the CPU ratio on a loaded host).
- **Read-buffer-only effect**: syscalls stream-8B/64B 4094 -> 2102 (-48.7%), stream-4KB 4246 -> 2383 (-43.9%); `pair_x` 1.29x (8B/64B), 1.15x (4KB). Ping-pong stays at 8 syscalls/RTT (latency chain cannot batch).
- 4 KB stream cost is ~2.1 us/message, close to the ~2.0 us/message of two raw syscalls (single-thread bare send+recv).

### M>1

- **Stream** (send aggregation + 256 KB caps), `pair_x` at M=2 / M=8: 8B 10.12x / 4.98x, 64B 9.35x / 7.58x, 4KB 2.48x / 1.91x. CPU ratio at M=2/4/8: 64B 9.24x / 5.04x / 5.01x, 4KB 2.25x / 2.52x / 1.65x. M=2 stream-4KB syscalls 39959 -> 1266 (-96.8%). M=1 syscall counts are unchanged by this step.
- **Idle spin** (25 us base): pp-1p M=2 1.56x, M=8 2.09x; udp-1p M=2 1.74x, M=8 2.05x; pp-8p/pp-32p/stream/udp-8p/fanin 0.99x-1.06x. Adaptive spin + hit window: pp-8p M=8 1.03x-1.10x, fanin M=8 1.12x in a quieter window; M=1 unchanged (0.98x-1.01x).
- **Read-buffer spinlock** (M>1): stream-8B M=4 1.28x, M=8 1.10x; pp-8p M=8 1.05x; UDP unaffected (no read buffer).
- **Receive heuristics**: pp-1p M=4 1.17x (M=8 noisy); pp-8p M=4 1.05x-1.06x; pp-32p M=4 1.09x; udp-8p M=4/M=8 1.04x-1.07x; stream M>1 1.02x-1.20x (stream-8B M=8 1.20x, stream-64B M=4 1.13x, stream-4KB M=4 1.17x).
- **Syscalls per message** (pp-8p M=8, 24000 messages): 3.02 -> 2.12 with spin prefill (poll 24494 -> 159, -99.4%; +2716 prefill `EAGAIN` probes). pp-1p M=8 with folded blocking recv: 10.5 -> 4.5 per RTT (C pthread blocking send/recv is 4.0). M>1 stream after buffering: ~636 syscalls for 40000 8B messages, wait/wakeup near zero.
- **Wake latency** (pp RTT us, p50/p99, no-GIL which is now the only mode): M=1 5.4/7.7; spin 25 us M=2 8.9/13.3, M=3 10.3/18.8, M=8 9.0/19.5; spin 0 M=2 13.1/18.1, M=3 14.8/23.0, M=8 18.7/29.6. Spin reduces p50 by 25-52% and p99 by 18-34%.
- **M scaling** (wall clock T(1)/T(M), quiet window loadavg 9-10): multi-connection scales: pp-8p 1.19x (M=2) / 2.00x (M=4) / 1.89x (M=8); pp-32p 1.23x / 2.24x / 2.93x; udp-8p 1.45x / 2.77x / 3.13x. Single-pair ping-pong and single-stream are slower than M=1 at M>1 (stream 0.32x-0.70x, pp-1p 0.53x-0.56x): each RTT/handoff pays a cross-core kernel wakeup plus extra syscall retries. fanin is M-insensitive (0.89x-1.04x; bottleneck is 16 worker exit/join wakes). M=4 is the current knee for multi-connection workloads. Absolute scaling drifts widely with load (udp-8p M=8 ranged 2.85x-5.16x across windows), so the gate uses same-run baseline scaling, not recorded absolutes.
- **Stability**: `gate.py --stability 100 --ms 1,3,8` over 4 scenarios x 3 M passes 1198-1199/1200; the only recurring failure is the known udp-8p M>1 exit hang flake (~0.2-0.5%, also present on the baseline runtime; UDP bypasses buffering). `stress.py` M>1 matrices pass 420/420 and 240/240 hard-failure-free. Known pre-existing test flakes unrelated to net: `vthread_green_threads`/`net_udp_vthread` line-order interleaving at M=3/8, `vthread_exit_drain` stdout/stderr merge order at M=3, `mn_cross_m_free` M=8 occasional SIGSEGV on the baseline runtime.
- **Functional equivalence**: `check_rt.sh` compares base/new runtime output byte-for-byte at M=1/3/8 for all 16 `net_*.py` cases plus vthread/mn groups; `stress.py --functional` verifies output consistency across M and modes.

## Known Gaps and Next Steps

- **IPv6**: not wired; `net_resolve4` is fixed to `AF_INET`. Generic `getsockname`/`getpeername` mixed tuple return needs a mixed-element tuple construction helper (v1 exposes only port and host helpers).
- **DNS**: `resolve` still blocks directly in `getaddrinfo`; M:N/async resolution is not implemented.
- **Async integration**: `asyncio.wait_readable` / `wait_writable` sharing an event loop with net suspension points is not done; `wait_readable`/`wait_writable` remain the intended single suspension interface.
- **Event-driven fd registration**: waiting uses per-M `poll(2)` plus 1 ms fallback for full wait sets and finite timeouts; epoll/kqueue registration into a scheduler park queue is the next step for true event-driven M:N.
- **Batch datagram APIs** (`recvmmsg`/`sendmmsg`) are deliberately not implemented: benchmark queue depth is always 1 for ping-pong traffic, so batching would return one datagram and save no syscalls; real benefit needs burst-receive services and a new API (for example `recvfrom_many`) or a user-space queue. Send-side cross-call batching beyond `send_all` aggregation would need a send queue that changes `sendto` semantics ("handed to kernel before return").
- **UDP `recvfrom` folding**: no folded blocking recv for datagrams (no read buffer, so no "one message per call" criterion); only wait-first applies.
- **Folded blocking recv scope**: cannot be relaxed to `poll_n > 0`; it starves other fd waiters on the same M (0.63x-0.70x measured). Multi-vthread-per-M safe folding needs scheduler-proxied reads (the scheduler completes the read for the yielding vthread) or a preemptible wake channel.
- **Spin prefill scope**: only pays off when `poll_n <= 2`; above that per-fd prefill loses to one `poll(0)` (0.92x-0.94x at pp-32p M=8 before the gate). No kernel primitive checks N fds with one recv, so `poll` is already optimal for larger wait sets.
- **Read-buffer memcpy**: not eliminated; returned `bytes` has its own RC lifetime, and zero-copy would need view objects or ownership transfer into the string, risking dangling pointers/leaks. Remaining 4 KB cost is dominated by this memcpy plus per-message `bytes` allocation.
- **Entry best-effort flush retries**: ~3k `EAGAIN` attempts per 40k-message run (one per recv entry); a "tried this burst" flag could remove them but needs cross-fd semantics validation.
- **Default socket-buffer tuning**: no default `SO_RCVBUF`/`SO_SNDBUF` tuning; it changes how often blocking happens, not the syscall count, and adds memory use. Users can call `setsockopt_int`.
- **Direct wake and fan-in batching**: in-process `socketpair` direct wake (the sender pushes the waiting vthread into its home M run queue) was measured and rejected; registration/atomic work and futexes cost more than the kernel wakeup in steady state. Fan-in wake batching cannot help: each worker exit needs a cross-M wakeup to satisfy `join`, and the 16 sends use different fds, so per-fd aggregation cannot merge them.
- **M>1 send buffer sizing**: not adaptive to `SO_SNDBUF` or message size (shrinking the 256 KB cap regressed 4 KB stream CPU by 28%); M>1 single-flow stream scaling below M=1 is structural (cross-core wakeups).
- **Read-buffer lock ownership**: per-fd lock is a spinlock at M>1 and zero-lock at M=1; a "first M owns the fd lock-free, permanently switch to locking when a second M appears" protocol is not implemented.
- **Windows**: Winsock2 implementation matches POSIX signatures, but send aggregation, read buffering, fast I/O switches and spin prefill are POSIX-only.
- **Further work** on timer-driven event timeouts, multi-waiter prefill and full async/await adaptation is tracked in [vthread.md](vthread.md) and [mn-concurrency.md](mn-concurrency.md).
