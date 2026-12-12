# 非根 M 上的定时任务也必须在进程退出前运行完。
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
