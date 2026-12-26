# UAF when major GC triggers during destructor cascade
# Container dtor decs each element; when a child hits zero it runs __del__ before dtor.
# Previously heavy tracked allocation in __del__ -> major GC triggers when parent container was already
# unlinked from GC heap chain, but its buffer still held unprocessed siblings -- unreachable
# nodes freed as garbage; then parent dtor dec'd freed memory.
# Fix: no new collection during dtor cascade (deferred to next allocation after cascade).
# Under ASan previous code is deterministic heap-use-after-free; normal builds silent heap corruption.


class Holder:
    def __del__(self) -> None:
        # pure tracked allocation (list containing str, enters GC accounting) to exceed major threshold.
        junk = []
        i = 0
        while i < 200000:
            junk.append(['xxxxxxxxxx'])
            i += 1
        junk = None


payload = [Holder(), [1, 2, 3, 4, 5]]
payload = None
print('cascade done')
# --- expect ---
# cascade done
