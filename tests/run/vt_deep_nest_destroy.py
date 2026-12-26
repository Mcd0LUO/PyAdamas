# vthread stack is only 256 KiB (vt_stack_bytes in runtime/rt_vthread.c),
# chained destruction of deeply nested containers must also be protected by C recursion depth gate -- previously
# dropping 100k-deep nested lists overflowed stack with SIGSEGV (~60k levels on 8 MiB main stack).

N = 100000


def worker(done):
    node = []
    i = 0
    while i < N:
        node = [node]
        i += 1
    print('vt built')
    node = None
    print('vt dropped')
    done.send(1)


done = make_chan(int, 1)
h = go worker(done)
done.recv()
join(h)
print('join ok')
# --- expect ---
# vt built
# vt dropped
# join ok
