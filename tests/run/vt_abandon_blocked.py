# Shutdown: abandoning a permanently blocked vthread must not UAF.
#
# Bug: pa_vt_shutdown's cleanup loop was written as
#     for (PaVt* vt = vt_all; vt; vt = vt->all_next)
#         if (...) vt_abandon(vt);
# and the trailing pa_rc_dec(vt) in vt_abandon can drop the refcount to zero and trigger vt_destroy,
# which unlinks the node from vt_all and frees it. Reading vt->all_next after the body returns is a UAF.
#
# Observed (ASan): heap-use-after-free in pa_vt_shutdown, freed by vt_abandon.
# Trigger: `go f()` starts a vthread without join and without storing the handle (bare go),
# and the vthread blocks forever on chan.recv() -- at exit it can neither drain to completion
# nor be joined, so it must be abandoned.
#
# Fix: take next before abandoning.
#
# This case only checks "process exits normally, output complete" (in release builds the UAF does not report but the heap is corrupted;
# the ASan suite covers that).


def blocked_forever(ch) -> None:
    # This chan will never have a sender, so this vthread blocks forever.
    ch.recv()


def main() -> None:
    c = make_chan(int, 0)
    go blocked_forever(c)
    print('main end')


main()

# --- expect ---
# main end
