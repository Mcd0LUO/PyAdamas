# pyadamas: vt-isolate
# 0.862：编译期只看静态类型，unknown 实参挡不住；运行期 spawn 时再查闭包捕获值，
# 堆实参（非 channel / 非 vthread 句柄）抛 RuntimeError。
def worker(x) -> None:
    print("worker ran")


def spawn_it(y) -> None:
    h = go worker(y)
    join(h)


values = [1, 2, 3]
try:
    spawn_it(values)
except RuntimeError:
    print("rejected")

ok = spawn_it(7) if False else None
try:
    spawn_it(7)
except RuntimeError:
    print("should not happen")
print("done")

# --- expect ---
# rejected
# worker ran
# done
