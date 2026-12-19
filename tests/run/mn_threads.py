# M:N 骨架（0.749）：默认 M=1 下等价；PYADAMAS_VT_M=N 时应起 N-1 个 worker M，
# 输出与 M=1 逐字节一致（本轮 worker 空转待命，调度仍由 M0 负责）。
def worker() -> None:
    sleep(300)
    print("worker done")


h = go worker()
join(h)
print("main done")

# --- expect ---
# worker done
# main done
