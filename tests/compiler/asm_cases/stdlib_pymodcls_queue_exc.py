# canonical: flat module exception class -- raise queue.Full(msg) / except queue.Empty by name.
import queue

try:
    raise queue.Full("full")
except queue.Full:
    print("caught full")
q = queue.Queue()
q.put(1)
try:
    q.get_nowait()
except queue.Empty:
    print("caught empty")
print(q.empty())
