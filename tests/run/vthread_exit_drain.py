# Exit drain: unjoined vthreads run to completion; unjoined death exceptions are printed
def ok():
    print("drained ok")

def bad():
    raise ValueError("boom")

go ok()
go bad()
print("main end")
# --- expect ---
# main end
# drained ok
# pyadamas: uncaught ValueError in unjoined vthread 2: boom
