# subprocess run/communicate must pump stdin while draining stdout/stderr, including
# wrapped stdout/stderr file objects, and DEVNULL must stay writable on every stream.
import subprocess
import sys

_py = sys.executable if sys.argv[0].endswith(".py") else ("python" if sys.platform == "win32" else "python3")
big = 150000
echo = "import sys; sys.stdout.buffer.write(b'x' * 150000); sys.stdout.buffer.flush(); data = sys.stdin.buffer.read(); sys.stderr.buffer.write(b'got:' + str(len(data)).encode()); sys.stderr.buffer.flush()"
both = "import sys; sys.stdout.buffer.write(b'a' * 100000); sys.stdout.buffer.flush(); sys.stderr.buffer.write(b'b' * 100000); sys.stderr.buffer.flush()"

r = subprocess.run([_py, "-c", echo], input="y" * big, capture_output=True, text=True)
print("run", r.returncode, len(r.stdout), r.stderr)

p = subprocess.Popen([_py, "-c", echo], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
out, err = p.communicate("z" * big)
print("communicate", p.returncode, len(out), err)

p = subprocess.Popen([_py, "-c", both], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
so = p.stdout
se = p.stderr
out, err = p.communicate()
print("wrapped", p.returncode, len(out), len(err))

p = subprocess.Popen([_py, "-c", "import sys; sys.stdout.buffer.write(b'closed:' + str(sys.stdin.buffer.read() == b'').encode())"],
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
si = p.stdin
out, err = p.communicate()
print("wrapped-in", p.returncode, out)

r = subprocess.run([_py, "-c", "import sys; sys.stdout.buffer.write(b'z' * 100); sys.stderr.buffer.write(b'^' * 100)"],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print("devnull", r.returncode)
# --- expect ---
# run 0 150000 got:150000
# communicate 0 150000 got:150000
# wrapped 0 100000 100000
# wrapped-in 0 closed:True
# devnull 0
