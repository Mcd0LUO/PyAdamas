import os

base = "/tmp/pyadamas_pilot_os_finish"
try:
    os.mkdir(base)
except FileExistsError:
    pass
for e in os.listdir(base):
    p = base + "/" + e
    if os.path.isdir(p):
        for f in os.listdir(p):
            p2 = p + "/" + f
            if os.path.isdir(p2):
                for f2 in os.listdir(p2):
                    os.remove(p2 + "/" + f2)
                os.rmdir(p2)
            else:
                os.remove(p2)
        os.rmdir(p)
    else:
        os.remove(p)

print(os.path.isdir(base), os.path.exists(base), os.path.isfile(base))
f = base + "/a.txt"
fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 420)
print(os.write(fd, b"hello fd"))
print(os.lseek(fd, 0, 0))
os.close(fd)
fd = os.open(f, os.O_RDONLY)
print(os.read(fd, 5))
print(os.lseek(fd, 0, 0))
print(os.read(fd, 100))
fd2 = os.dup(fd)
print(os.lseek(fd2, 0, 0))
print(os.read(fd2, 3))
os.close(fd2)
os.close(fd)
fd = os.open(f, os.O_RDONLY)
fo = os.fdopen(fd, "r")
print(fo.read())
fo.close()

st = os.stat(f)
print(st.st_size)
print(st.st_mode & 61440 == 32768)
print(st.st_nlink >= 1)
print(st.st_uid == os.getuid())
st2 = os.lstat(base)
print(st2.st_mode & 61440 == 16384)
print(os.path.getsize(f))
print(os.path.getmtime(f) > 0)
print(os.path.samefile(f, f))

os.chmod(f, 384)
print(os.access(f, os.R_OK))
os.rename(f, base + "/b.txt")
print(os.path.exists(f), os.path.isfile(base + "/b.txt"))
os.makedirs(base + "/sub/deep", exist_ok=True)
print(os.path.isdir(base + "/sub/deep"))
print(len(os.listdir(base)))

rows = []
for r0, d0, f0 in os.walk(base):
    rel = r0[len(base):]
    rows.append(rel + "|" + ",".join(sorted(d0)) + "|" + ",".join(sorted(f0)))
rows.sort()
for row in rows:
    print("node", row)
print(os.getcwd() != "")

os.remove(base + "/b.txt")
os.rmdir(base + "/sub/deep")
os.rmdir(base + "/sub")
os.rmdir(base)
print("done")
