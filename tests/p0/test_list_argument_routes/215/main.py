import writerlib
a: list[int] = [1]
writerlib.Writer().change(xs=a)
print(a)
