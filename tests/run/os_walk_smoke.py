# os.walk smoke test: regression after fixing heap-use-after-free.
# Build a fixed-shape small tree and print only readdir-order-independent numbers (depth/file counts).
# Directory name includes pid and cleans up: the case must be rerunnable and not depend on leftovers in /tmp.
import os

base = 'walk_smoke_' + str(os.getpid())
os.mkdir(base)
os.mkdir(base + '/a')
os.mkdir(base + '/b')
os.mkdir(base + '/a/c')
f = open(base + '/f0.txt', 'w')
f.write('x')
f.close()
f = open(base + '/a/f1.txt', 'w')
f.write('y')
f.close()
f = open(base + '/a/c/f2.txt', 'w')
f.write('z')
f.close()

levels = 0
nfiles = 0
first = ''
for root, dirs, files in os.walk(base):
    levels += 1
    nfiles += len(files)
    if levels == 1:
        first = root
print(levels, nfiles)
print(first == base)

# Self-cleanup (walk finished; delete bottom-up by known shape)
os.unlink(base + '/a/c/f2.txt')
os.rmdir(base + '/a/c')
os.unlink(base + '/a/f1.txt')
os.rmdir(base + '/a')
os.rmdir(base + '/b')
os.unlink(base + '/f0.txt')
os.rmdir(base)

# --- expect ---
# 4 3
# True
