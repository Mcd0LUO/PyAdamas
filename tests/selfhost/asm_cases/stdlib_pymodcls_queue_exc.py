# R48 canonical：模块扁平异常类 —— raise queue.Full(msg) / except queue.Empty 按名匹配。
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
