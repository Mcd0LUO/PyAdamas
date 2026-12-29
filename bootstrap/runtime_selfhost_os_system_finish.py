import os

print(os.cpu_count() >= 1)
print(os.getpid() > 0, os.getppid() >= 0, os.getuid() >= 0, os.geteuid() >= 0)
print(len(os.urandom(8)), isinstance(os.urandom(4), bytes))
print(os.strerror(2))
u = os.uname()
print(u.sysname == "Linux", len(u.nodename) > 0, len(u.release) > 0)
print(os.system("exit 0"))

key = "PYADAMAS_PILOT_OS_SYSTEM_KEY"
print(os.getenv(key))
print(os.getenv(key, "fallback"))
os.environ[key] = "v1"
print(os.getenv(key), os.environ[key])
os.environ[key] += "2"
print(os.environ[key])
os.environ.update({key: "v3"})
print(os.environ[key])
print(os.environ.pop(key), os.getenv(key))
os.environ[key] = "v4"
del os.environ[key]
print(key in os.environ, os.getenv(key))
print(os.getenv(key, "fallback"))

old = os.umask(63)
cur = os.umask(old)
os.umask(old)
print(cur == 63)
