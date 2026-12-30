# Non-leaf self-hosted functools.reduce module.
# The tiny register-ABI trampolines pa_call2/pa_call2_f remain in the C shim.
cimport rt_abi as rt


def pa_functools_reduce(fn: ptr, xs: ptr[PaList], init: int, has_init: int) -> int:
    if fn == 0:
        rt.pa_raise_c("TypeError", "reduce() arg 1 must be a function")
    n = xs.len if xs != 0 else 0
    if has_init == 0 and n == 0:
        rt.pa_raise_c("TypeError", "reduce() of empty iterable with no initial value")
    if n == 0:
        rt.pa_rc_inc_unknown(init)
        return init
    data: ptr[int] = xs.data
    acc = 0
    i = 0
    if has_init != 0:
        acc = init
        i = 0
    else:
        acc = data[0]
        i = 1
    rt.pa_rc_inc_unknown(acc)
    while i < xs.len:
        nx = rt.pa_call2(fn, acc, data[i])
        rt.pa_rc_dec_unknown(acc)
        acc = nx
        i += 1
    return acc


def pa_functools_reduce_f(fn: ptr, xs: ptr[PaList], init: float, has_init: int) -> float:
    if fn == 0:
        rt.pa_raise_c("TypeError", "reduce() arg 1 must be a function")
    n = xs.len if xs != 0 else 0
    if has_init == 0 and n == 0:
        rt.pa_raise_c("TypeError", "reduce() of empty iterable with no initial value")
    if n == 0:
        return init
    d: ptr[float] = xs.data
    acc = 0.0
    i = 0
    if has_init != 0:
        acc = init
        i = 0
    else:
        acc = d[0]
        i = 1
    while i < xs.len:
        acc = rt.pa_call2_f(fn, acc, d[i])
        i += 1
    return acc
