import os

path = "/tmp/pyadamas_r50_with_file_ctx.txt"
with open(path, "w") as f:
    f.write("hello")
    f.write(" world")
with open(path, "r") as f:
    print(f.read())
os.remove(path)
print("removed")

# --- expect ---
# hello world
# removed
