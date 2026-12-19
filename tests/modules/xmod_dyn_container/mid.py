# 0.875：BUG_XMOD_CONTAINER 的原始形状——跨模块 unknown 容器元素 + 动态方法调用。
# 契约要求动态值显式标注 Any；元素在运行期按名字解析方法（单态 cache）。
from defs import Box


def first_get(xs: Any) -> int:
    first = xs[0]
    return first.get()


def only_box(xs: Any) -> int:
    if isinstance(xs[0], Box):
        return xs[0].get()
    return 0
