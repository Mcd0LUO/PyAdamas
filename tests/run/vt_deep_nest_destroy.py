# R54：vthread 栈只有 256 KiB（runtime/rt_vthread.c 的 vt_stack_bytes），
# 深嵌套容器的链式析构必须同样受 C 递归深度闸保护 —— 基线在 10 万层
# 嵌套 list 的 drop 上爆栈 SIGSEGV（主栈 8 MiB 时约 6 万层触发）。

N = 100000


def worker(done):
    node = []
    i = 0
    while i < N:
        node = [node]
        i += 1
    print('vt built')
    node = None
    print('vt dropped')
    done.send(1)


done = make_chan(int, 1)
h = go worker(done)
done.recv()
join(h)
print('join ok')
# --- expect ---
# vt built
# vt dropped
# join ok
