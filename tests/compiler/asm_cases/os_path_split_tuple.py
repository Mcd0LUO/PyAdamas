# os.path.split/splitext tuple[str, str] return + tuple printing.
# (unpacking a, b = ... is not modeled; index/full printing used here.)
import os

print(os.path.split("/tmp/x/y.txt"))
print(os.path.split("/tmp/x/y.txt")[1])
print(os.path.splitext("a/b.tar.gz"))
print(os.path.splitext("a/b.tar.gz")[0])
