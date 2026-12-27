# Streaming stdin/pipe reads.
# Regression: glibc fread loops read(2) to fill requested size, blocks until EOF if writer stays open.
# Text-mode pre-read changed to one streaming read(2) on fd: readline returns once a line arrives, read(n)
# keeps reading until n bytes (CPython buffered semantics), read() until EOF.
import subprocess
import sys
import time

_py = sys.executable if sys.argv[0].endswith(".py") else ("python" if sys.platform == "win32" else "python3")

# 1) child writes one line then keeps pipe open 1s: readline must return immediately (< 0.5s).
p = subprocess.Popen([_py, "-c", "import sys, time; sys.stdout.buffer.write(b'hello\\n'); sys.stdout.buffer.flush(); time.sleep(0.6)"], stdout=subprocess.PIPE)
t0 = time.time()
line = p.stdout.readline()
dt = time.time() - t0
print("readline fast:", dt < 0.5)
print("readline:", len(line), line)
p.wait()

# 2) exact read(6): bytes arrive in two batches 0.3s apart, must fill 6 bytes before returning.
p = subprocess.Popen([_py, "-c", "import sys, time; sys.stdout.buffer.write(b'abc'); sys.stdout.buffer.flush(); time.sleep(0.15); sys.stdout.buffer.write(b'def'); sys.stdout.buffer.flush(); time.sleep(0.15)"],
                     stdout=subprocess.PIPE)
s = p.stdout.read(6)
print("read6:", len(s), s)
p.wait()

# 3) read() until EOF (writer writes twice then closes).
p = subprocess.Popen([_py, "-c", "import sys, time; sys.stdout.buffer.write(b'xy'); sys.stdout.buffer.flush(); time.sleep(0.1); sys.stdout.buffer.write(b'z'); sys.stdout.buffer.flush()"], stdout=subprocess.PIPE)
all_s = p.stdout.read()
print("read all:", all_s)
p.wait()

# 4) for line in file object: iterate lines to EOF.
p = subprocess.Popen([_py, "-c", "import sys; sys.stdout.buffer.write(b'a\\nb\\nc\\n'); sys.stdout.buffer.flush()"], stdout=subprocess.PIPE)
n = 0
for ln in p.stdout:
    n += 1
print("iter lines:", n)
p.wait()

# 5) write + flush: without flushing Popen pipe writer child sees nothing; immediately readable after flush.
p = subprocess.Popen([_py, "-c", "import sys; b = sys.stdin.buffer.read(4); sys.stdout.buffer.write(b); sys.stdout.buffer.flush()"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
p.stdin.write("ping")
p.stdin.flush()
print("flush:", p.stdout.read(4))
p.stdin.close()
p.wait()

# --- expect ---
# readline fast: True
# readline: 6 hello
#
# read6: 6 abcdef
# read all: xyz
# iter lines: 3
# flush: ping
