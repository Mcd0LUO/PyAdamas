# R48 canonical：模块类方法的关键字实参 + 默认实参补全（stage0 bind_args 序）。
import queue

q = queue.Queue(maxsize=0)
q.put(7, block=False)
q.put(8, block=True, timeout=0.5)
print(q.get(True, 0.25), q.get(timeout=0.5))
print(q.qsize())
