# subprocess.run 的 stdin/stdout/stderr 关键字：PIPE/DEVNULL/STDOUT/继承 与
# file 对象重定向；CompletedProcess 的 returncode/stdout/stderr 与 CPython 对齐。
import subprocess
import tempfile
from pathlib import Path

d = Path(tempfile.mkdtemp())
out = d / "out.txt"

r = subprocess.run(["/bin/sh", "-c", "echo out; echo err 1>&2"],
                   capture_output=True, text=True)
print("cap", r.returncode, repr(r.stdout), repr(r.stderr))

r = subprocess.run(["/bin/sh", "-c", "echo piped"], stdout=subprocess.PIPE, text=True)
print("stdout_pipe", r.returncode, repr(r.stdout))

r = subprocess.run(["/bin/sh", "-c", "echo dropped"], stdout=subprocess.DEVNULL)
print("stdout_devnull", r.returncode)

r = subprocess.run(["/bin/sh", "-c", "echo merged; echo both 1>&2"],
                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
print("stderr_stdout", r.returncode, repr(r.stdout))

with open(str(out), "w") as f:
    r = subprocess.run(["/bin/sh", "-c", "echo redirected; echo bad 1>&2"],
                       stdout=f, stderr=subprocess.PIPE, text=True)
print("file_out", r.returncode, repr(r.stderr))
print("file_content", repr(out.read_text()))

r = subprocess.run(["/bin/sh", "-c", "read x; echo got:$x"],
                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
print("stdin_pipe", r.returncode, repr(r.stdout))

r = subprocess.run(["/bin/sh", "-c", "echo ignored"],
                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
print("stdin_devnull", r.returncode, repr(r.stdout))

r = subprocess.run(["/bin/sh", "-c", "exit 3"], capture_output=True)
print("rc", r.returncode)
# --- expect ---
# cap 0 'out\n' 'err\n'
# stdout_pipe 0 'piped\n'
# stdout_devnull 0
# stderr_stdout 0 'merged\nboth\n'
# file_out 0 'bad\n'
# file_content 'redirected\n'
# stdin_pipe 0 'got:\n'
# stdin_devnull 0 'ignored\n'
# rc 3
