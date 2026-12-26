# canonical: module class method keyword args + default arg fill (stage0 bind_args order).
import queue

q = queue.Queue(maxsize=0)
q.put(7, block=False)
q.put(8, block=True, timeout=0.5)
print(q.get(True, 0.25), q.get(timeout=0.5))
print(q.qsize())
