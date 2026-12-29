import os

path = "/tmp/pyadamas_pilot_file_finish.txt"
with open(path, "w") as f:
    print(f.name == path, f.mode, f.closed, f.readable(), f.writable(), f.seekable())
    f.write("alpha\nbeta\n")
    print(f.tell() > 0)
    f.flush()

with open(path, "r") as f:
    print(f.mode, f.encoding.lower(), f.errors)
    print(f.readline() == "alpha\n")
    print(f.readline() == "beta\n")
    print(f.readline() == "")
    print(f.closed)

with open(path, "r") as f:
    lines = f.readlines()
    print(len(lines), lines[0] == "alpha\n", lines[1] == "beta\n")
    f.seek(0)
    print(f.read())
    f.seek(2)
    print(f.read(3))

with open(path, "rb") as f:
    print(f.mode, f.readable(), f.writable())
    data = f.read()
    print(len(data))

with open(path, "a") as f:
    f.write("gamma\n")
with open(path, "r") as f:
    print(len(f.read()))

with open(path, "r+") as f:
    f.truncate(5)
    f.seek(0)
    print(f.read())

with open(path, "r") as f:
    print(f.fileno() >= 0, f.isatty())

with open(path, "r", encoding="latin-1") as f:
    print(f.encoding)

os.remove(path)
print("done")
