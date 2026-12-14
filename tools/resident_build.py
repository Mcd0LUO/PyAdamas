"""Local build-batch supervisors. No test program, ELF or compiler state is reused."""
from collections import Counter
from contextlib import contextmanager
import os
from pathlib import Path
import select
import signal
import subprocess
import tempfile
import threading
import time


class Worker:
    def __init__(self, driver, package, env):
        self.log = tempfile.TemporaryFile(dir=package)
        self.requests = 0
        self.failed = False
        try:
            self.proc = subprocess.Popen([driver, "build-batch"], cwd=package, env=env,
                                         start_new_session=True, bufsize=0, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=self.log)
        except BaseException:
            self.log.close()
            raise

    def stop(self):
        # Descendant assembler/linker processes share this private process group.
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self.proc.wait()

    def close(self):
        try:
            self.proc.stdin.close()
            try:
                rc = self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.stop()
                raise RuntimeError("resident compiler did not exit")
            if rc != int(self.failed) or self.proc.stdout.read(1):
                raise RuntimeError(f"resident compiler final status mismatch: {rc}")
        finally:
            self.proc.stdout.close()
            self.log.close()

    def request(self, opt, src, exe, timeout):
        line = f"-O{opt}\t{src}\t{exe}\n".encode()
        deadline = time.monotonic() + timeout
        offset = os.fstat(self.log.fileno()).st_size
        if self.proc.stdin.write(line) != len(line):
            raise RuntimeError("incomplete resident request")
        # A single reply is at most three digits and a newline. Do not use
        # readline after select: a partial reply still needs a deadline.
        buf = b""
        poll = select.poll()
        poll.register(self.proc.stdout, select.POLLIN)
        while not buf.endswith(b"\n"):
            left = deadline - time.monotonic()
            if left <= 0 or not poll.poll(max(1, int(left * 1000))):
                raise TimeoutError("resident compiler timed out")
            block = os.read(self.proc.stdout.fileno(), 8)
            if not block or len(buf) + len(block) > 4:
                raise RuntimeError("missing or corrupt resident status")
            buf += block
        if not buf[:-1].isdigit() or int(buf) > 255:
            raise RuntimeError("invalid resident status")
        rc = int(buf)
        self.requests += 1
        self.failed |= rc != 0
        diag = os.pread(self.log.fileno(), 4096, offset).decode(errors="replace") if rc else ""
        return rc, diag


class Supervisors:
    """One pool per optimization level and isolated package, keyed by driver/env."""
    def __init__(self, package):
        self.package = Path(package)
        self.lock = threading.Lock()
        self.idle = {}
        self.stats = Counter()

    @contextmanager
    def acquire(self, driver, env):
        # The supervisor is not coupled to the program temporary directory.
        # Its forked workers make PID-specific directories under this package.
        env = dict(env, TMPDIR=str(self.package))
        key = (driver, tuple(sorted(env.items())))
        with self.lock:
            idle = self.idle.setdefault(key, [])
            worker = idle.pop() if idle else None
        if worker is None:
            worker = Worker(driver, self.package, env)
            with self.lock:
                self.stats["starts"] += 1
        try:
            yield worker
        except BaseException:
            worker.stop()
            worker.proc.stdin.close()
            worker.proc.stdout.close()
            worker.log.close()
            raise
        else:
            with self.lock:
                self.stats["requests"] += 1
                idle.append(worker)

    def build(self, driver, env, opt, src, exe, timeout):
        try:
            with self.acquire(driver, env) as worker:
                rc, diag = worker.request(opt, src, exe, timeout)
            return rc, diag, False
        except (OSError, RuntimeError) as exc:
            # Never retry a lost or rejected request as a successful direct build.
            return 125, str(exc), isinstance(exc, TimeoutError)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        errors = []
        for idle in self.idle.values():
            for worker in idle:
                try:
                    worker.close()
                except (OSError, RuntimeError) as exc:
                    errors.append(str(exc))
        if errors:
            raise RuntimeError("; ".join(errors))
