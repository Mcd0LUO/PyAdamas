# R47 B04：os.path.split/splitext 的 tuple[str, str] 返回值 + tuple 打印。
# （解包赋值 a, b = ... 属 B24 未建模面，这里用下标/整体打印形态。）
import os

print(os.path.split("/tmp/x/y.txt"))
print(os.path.split("/tmp/x/y.txt")[1])
print(os.path.splitext("a/b.tar.gz"))
print(os.path.splitext("a/b.tar.gz")[0])
