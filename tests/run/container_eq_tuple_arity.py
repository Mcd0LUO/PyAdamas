# 容器相等：一边元素类型未知时，定长元组的长度仍然必须参与判等。
#
# 回归点：lower_container_eq 在一边元素链全 'x' 时把两边都降级成 'x' 链，
# 这条降级只能影响「元素怎么比」，不能丢掉长度比较 —— chain_list_eq 的
# `a->len != b->len` 是链无关的第一道判据。
#
# 对拍：python3 tests/run/container_eq_tuple_arity.py 逐字节一致。


def arity() -> None:
    a: tuple = (1, 2)
    print('arity-eq', a == (1, 2))
    print('arity-short', a == (1,))
    print('arity-long', a == (1, 2, 3))


def nested_tuple() -> None:
    c: tuple = ((1, 2), (3,))
    print('nested-tuple-eq', c == ((1, 2), (3,)))
    print('nested-tuple-ne', c == ((1, 2), (3, 4)))


def hetero_tuple() -> None:
    # 定长异构元组本来就退 'x'；与同类比较按内容判等。
    h = (1, 'a')
    print('hetero-eq', h == (1, 'a'))
    print('hetero-ne', h == (1, 'b'))


arity()
nested_tuple()
hetero_tuple()

# --- expect ---
# arity-eq True
# arity-short False
# arity-long False
# nested-tuple-eq True
# nested-tuple-ne False
# hetero-eq True
# hetero-ne False
