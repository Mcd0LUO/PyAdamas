# subprocess.run stdin/stdout/stderr keywords: PIPE/DEVNULL/STDOUT/inherit and
# file object redirection; CompletedProcess returncode/stdout/stderr aligned with CPython.
import subprocess
import sys
import tempfile
from pathlib import Path

_py = sys.executable if sys.argv[0].endswith(".py") else ("python" if sys.platform == "win32" else "python3")
d = Path(tempfile.mkdtemp())
out = d / "out.txt"

r = subprocess.run([_py, "-c", "import sys; sys.stdout.buffer.write(b'out\\n'); sys.stdout.buffer.flush(); sys.stderr.buffer.write(b'err\\n'); sys.stderr.buffer.flush()"],
                   capture_output=True, text=True)
print("cap", r.returncode, repr(r.stdout), repr(r.stderr))

r = subprocess.run([_py, "-c", "import sys; sys.stdout.buffer.write(b'piped\\n'); sys.stdout.buffer.flush()"], stdout=subprocess.PIPE, text=True)
print("stdout_pipe", r.returncode, repr(r.stdout))

r = subprocess.run([_py, "-c", "import sys; sys.stdout.buffer.write(b'dropped\\n'); sys.stdout.buffer.flush()"], stdout=subprocess.DEVNULL)
print("stdout_devnull", r.returncode)

r = subprocess.run([_py, "-c", "import sys; sys.stdout.buffer.write(b'merged\\n'); sys.stdout.buffer.flush(); sys.stderr.buffer.write(b'both\\n'); sys.stderr.buffer.flush()"],
                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
print("stderr_stdout", r.returncode, repr(r.stdout))

with open(str(out), "w") as f:
    r = subprocess.run([_py, "-c", "import sys; sys.stdout.buffer.write(b'redirected\\n'); sys.stdout.buffer.flush(); sys.stderr.buffer.write(b'bad\\n'); sys.stderr.buffer.flush()"],
                       stdout=f, stderr=subprocess.PIPE, text=True)
print("file_out", r.returncode, repr(r.stderr))
print("file_content", repr(out.read_text()))

r = subprocess.run([_py, "-c", "import sys; x = sys.stdin.readline().strip(); sys.stdout.buffer.write(('got:' + x + '\\n').encode()); sys.stdout.buffer.flush()"],
                   stdout=subprocess.PIPE, text=True, input="hello\n")
print("stdin_pipe", r.returncode, repr(r.stdout))

r = subprocess.run([_py, "-c", "import sys; sys.stdout.buffer.write(b'ignored\\n'); sys.stdout.buffer.flush()"],
                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
print("stdin_devnull", r.returncode, repr(r.stdout))

r = subprocess.run([_py, "-c", "import sys; sys.exit(3)"], capture_output=True)
print("rc", r.returncode)
# --- expect ---
# cap 0 'out\n' 'err\n'
# stdout_pipe 0 'piped\n'
# stdout_devnull 0
# stderr_stdout 0 'merged\nboth\n'
# file_out 0 'bad\n'
# file_content 'redirected\n'
# stdin_pipe 0 'got:hello\n'
# stdin_devnull 0 'ignored\n'
# rc 3
