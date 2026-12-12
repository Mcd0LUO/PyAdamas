# 工作线程内层 try 不匹配 except（嵌套 try/except/finally）：零开销展开必须
# 越过跳板落进 catch-all LP，异常存进 handle 由 join 重抛；finally 照常执行，
# 进程不能按未捕获退出。
# contract: docs/vthread-design.md:85-88 — 逃出的异常保存到 handle，join 再抛。
def leaf(msg: str):
    raise ValueError(msg)


def worker():
    try:
        try:
            leaf("boom")
        except KeyError:
            print("inner mismatch")
        finally:
            print("cleanup")
    except LookupError:
        print("outer mismatch")


def plain():
    try:
        raise ValueError("plain")
    finally:
        print("plain cleanup")


h = go worker()
try:
    join(h)
except ValueError as e:
    print("caught", str(e))
h2 = go plain()
try:
    join(h2)
except ValueError as e:
    print("caught2", str(e))
print("done")
# --- expect ---
# cleanup
# caught boom
# plain cleanup
# caught2 plain
# done
