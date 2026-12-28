# CPython oracle for P1-1a list copy, repeat, slice, extend, insert, del, and *=.
xs: list[int] = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
cp = xs.copy()
cp[0] = 99
print(xs[0], cp[0], len(cp))

rep = [1, 2, 3] * 4
print(rep, [1, 2] * 0, [1, 2] * -3)

print(xs[1:10:1])
print(xs[0:12:2])
print(xs[11:1:-1])
print(xs[::-1])
print(xs[-10:-1])
print(xs[10:2])

ext: list[int] = [100, 101]
ext.extend(xs)
print(len(ext), ext)
ext.extend(ext)
print(len(ext), ext[0], ext[14], ext[-1])

ins: list[int] = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]
ins.insert(0, -1)
ins.insert(5, 55)
ins.insert(-1, 88)
ins.insert(100, 999)
print(ins)

del ins[0]
del ins[2]
del ins[-1]
print(ins)

ir: list[int] = [7, 8, 9]
ir *= 4
print(ir)
ir *= 0
print(len(ir))

fs: list[float] = [0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5]
fcp = fs.copy()
print(fcp[0], fcp[-1], len(fcp[::-1]))

try:
    print(xs[::0])
except ValueError as e:
    print("slice_err", str(e))
try:
    del xs[100]
except IndexError as e:
    print("del_err", len(str(e)) > 0)
