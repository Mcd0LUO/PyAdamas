# Timed tasks on non-root Ms must also finish before process exit.
def worker(ms: int):
    if ms > 0:
        print("start")
        sleep(ms)
        print("done")

go worker(0)
go worker(60)
sleep(10)

# --- expect ---
# start
# done
