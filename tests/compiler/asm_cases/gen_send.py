# yield expression receives send value + next()/send() call surface
# (send value static type unknown -> passed through unknown domain; stage0 typecheck same)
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
