# 0.884（P2）：跨 M 释放路由——vthread 在别的 M 上分配的对象，主 M 丢弃时
# 由 owner M 的延迟释放队列处理（不在错误 M 上 unlink 堆链）。
# 输出与 M 数/调度无关；PYADAMAS_HEAP_PER_M=1 时走跨 M 路由路径。
buf: list = []


def worker(n: int) -> None:
    local: list = []
    for i in range(n):
        local.append(str(i))
    buf.append(local)


hs = []
for w in range(4):
    hs.append(go worker(200))
for h in hs:
    join(h)

print(len(buf))
total = 0
for sub in buf:
    total += len(sub)
print(total)

# 丢掉主 M 引用：这些容器/字符串由 worker M 分配，释放要走 owner 路由。
buf = []
print(len(buf))

# --- expect ---
# 4
# 800
# 0
