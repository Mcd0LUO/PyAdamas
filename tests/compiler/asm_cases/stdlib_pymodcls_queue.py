# canonical: module class queue.Queue -- constructor default args + put/get/qsize/empty/full.
import queue

q = queue.Queue()
q.put(1)
q.put_nowait(2)
print(q.qsize(), q.empty(), q.full())
print(q.get(), q.get_nowait())
print(q.empty())
q2 = queue.Queue(2)
print(q2.full(), q2.qsize())
