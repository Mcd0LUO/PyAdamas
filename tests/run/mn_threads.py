# M:N skeleton: equivalent with default M=1; with PYADAMAS_VT_M=N it should start N-1 worker Ms,
# with output byte-identical to M=1 (workers idle for now, scheduling still handled by M0).
def worker() -> None:
    sleep(300)
    print("worker done")


h = go worker()
join(h)
print("main done")

# --- expect ---
# worker done
# main done
