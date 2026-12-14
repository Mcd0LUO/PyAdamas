# R60：yield 表达式接收 send 值 + next()/send() 调用面
# （send 值静态类型未知 → 按 unknown 域透传；stage0 typecheck 同口径）
def echo():
    x = yield 0
    yield x
    y = yield 1
    yield y

a = echo()
print(next(a))
print(a.send(7))
print(next(a))
print(a.send("s"))
