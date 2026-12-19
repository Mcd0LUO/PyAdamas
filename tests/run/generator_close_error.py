# close() 期间子生成器 finally 抛出的异常必须向外传播，不能被吞掉；
# 传播前每一层委托的 finally 都要按由内到外执行。

log = []


def inner():
    try:
        yield 1
    finally:
        log.append("inner")
        raise ValueError("cleanup")


def outer():
    yield from inner()


it = outer()
print(next(it))
try:
    it.close()
except ValueError as e:
    print("caught ValueError:", e)
print(log)

# close 已经因异常失败：生成器已终止，再次 close 不再抛出。
it.close()
print("second close ok")
print(log)

chain = []


def leaf():
    try:
        yield 3
    finally:
        chain.append("leaf")
        raise ValueError("leaf cleanup")


def middle():
    try:
        yield from leaf()
    finally:
        chain.append("middle")


def top():
    try:
        yield from middle()
    finally:
        chain.append("top")


t = top()
print(next(t))
try:
    t.close()
except ValueError as e:
    print("caught ValueError:", e)
print(chain)

# --- expect ---
# 1
# caught ValueError: cleanup
# ['inner']
# second close ok
# ['inner']
# 3
# caught ValueError: leaf cleanup
# ['leaf', 'middle', 'top']
