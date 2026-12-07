# 退出收尾：永久阻塞的 vthread 被放弃时不 UAF（0.951 修）。
#
# 缺陷：pa_vt_shutdown 的清理循环写成
#     for (PaVt* vt = vt_all; vt; vt = vt->all_next)
#         if (...) vt_abandon(vt);
# 而 vt_abandon 末尾的 pa_rc_dec(vt) 可能让引用计数归零、触发 vt_destroy，
# 那里会把节点从 vt_all 摘掉并 free。循环体返回后再读 vt->all_next 就是 UAF。
#
# 实测（ASan）：heap-use-after-free in pa_vt_shutdown，freed by vt_abandon。
# 触发条件：`go f()` 起了 vthread 但没 join、没存 handle（裸 go），
# 且该 vthread 永久阻塞在 chan.recv() 上 —— 退出时既不能 drain 完成，
# 也不能 join，只能放弃。
#
# 修法：先取下 next 再 abandon。
#
# 本用例只看「进程正常退出、输出齐全」（release 构建下 UAF 不报错但堆已污染，
# 由 ASan 套件兜底）。


def blocked_forever(ch) -> None:
    # 这个 chan 永远不会有发送方，所以本 vthread 永久阻塞。
    ch.recv()


def main() -> None:
    c = make_chan(int, 0)
    go blocked_forever(c)
    print('main end')


main()

# --- expect ---
# main end
