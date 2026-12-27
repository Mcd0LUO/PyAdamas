# tell/seek on a write-only stream cannot rely on reading back. Large offsets only seek, without creating huge files.
import os

path = "pa-春天-" + str(os.getpid()) + ".tmp"
fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
os.close(fd)
try:
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        print(f.write("中\n"))
        print(f.seek(f.tell()))
        f.write("Z")
    fd = os.open(path, os.O_WRONLY | os.O_APPEND)
    os.write(fd, b"!")
    os.close(fd)
    print(os.path.exists(path), path in os.listdir("."), os.path.getsize(path))
    with open(path, "r", encoding="UTF_8", newline="") as r:
        print(r.read() == "中\r\nZ!")
    with open(path, "rb") as b:
        print(b.seek(2147483656), b.tell())
        print(b.seek(4294967303), b.tell())
    fd = os.open(path, os.O_RDONLY)
    print(os.lseek(fd, 4294967303, 0))
    os.close(fd)
    fd = os.open(path, os.O_WRONLY | os.O_TRUNC)
    os.write(fd, b"x" * 8191)
    os.write(fd, b"\xe4\xb8\xad\xe4")
    os.close(fd)
    with open(path, "r", encoding="utf-8", errors="replace") as r:
        print(r.read() == "x" * 8191 + "中�")
    with open(path, "r", encoding="utf-8", errors="ignore") as r:
        print(r.read() == "x" * 8191 + "中")
finally:
    os.remove(path)

# --- expect ---
# 2
# 5
# True True 7
# True
# 2147483656 2147483656
# 4294967303 4294967303
# 4294967303
# True
# True
