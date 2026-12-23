# P36 FIFO event queue.  Arrivals occur every three ticks; delays are
# 3 + (t mod 4), making deadlines monotonic.  Only the FIFO prefix can expire,
# and compacting the tail is part of the measured list-copy operation.
N = 104000
STEPS = 200
FNV_OFFSET = 2166136261
FNV_PRIME = 16777619
MASK = 4294967295

def fnv_int(h: int, value: int) -> int:
    text = str(value) + "\n"
    for i in range(len(text)):
        h = (h ^ ord(text[i])) * FNV_PRIME & MASK
    return h

def hex16(value: int) -> str:
    text = hex(value)[2:]
    while len(text) < 8:
        text = "0" + text
    return text

def simulate():
    pending = []
    done = 0
    dequeued_hash = FNV_OFFSET
    for t in range(STEPS):
        if t % 3 == 0:
            pending.append((t, 3 + (t % 4)))

        head = 0
        while head < len(pending):
            arrival, delay = pending[head]
            if arrival + delay <= t:
                done += 1
                dequeued_hash = fnv_int(dequeued_hash, arrival)
                head += 1
            else:
                break

        if head > 0:
            pending = pending[head:]

    tail_hash = FNV_OFFSET
    for arrival, _ in pending:
        tail_hash = fnv_int(tail_hash, arrival)
    return done, dequeued_hash, len(pending), tail_hash

done_total = 0
final_count_total = 0
dequeued_hash = FNV_OFFSET
final_hash = FNV_OFFSET
for _ in range(N):
    done, dequeued_hash, final_count, final_hash = simulate()
    done_total += done
    final_count_total += final_count

print("P36_QUEUE")
print("N=" + str(N))
print("done=" + str(done_total))
print("dequeued_hash=" + hex16(dequeued_hash))
print("final_count=" + str(final_count_total))
print("final_hash=" + hex16(final_hash))
print("")
