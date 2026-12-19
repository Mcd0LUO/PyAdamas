"""copy 模块的 pyadamas 子集（纯 pyadamas 源码，随编译器分发）。

**语义边界（重要）**：PyAdamas 是静态类型编译器，`isinstance` 不能把一个 unknown
形参收窄成具体容器类型，所以 copy / deepcopy 没法写成「一个函数处理所有容器」。
这里提供的是**按容器类型分开的显式入口**：

    copy_list(xs) / copy_dict(d) / copy_set(s) /
    deepcopy_list(xs) / deepcopy_dict(d) / deepcopy_set(s) / deepcopy_any(x)

以及一个 `copy(x)`：它按静态类型分派（调用点的实参类型已知时能正确选择）。
对 unknown 实参，`copy` 返回原值 —— 调用方应当改用上面的具体入口。

deepcopy 支持 list / dict / set / tuple（tuple 元素全为不可变对象时按
CPython 返回原 tuple，含可变元素时返回新 tuple），用 id→新对象的 memo
处理自引用/共享子结构（循环引用不会无限递归）。dict 的键和值都会递归
复制；标量原值返回。

与 CPython 的差异：没有 `__copy__` / `__deepcopy__` 协议（运行期动态协议，
本项目没有），也不递归类实例字段。
"""


def copy_list(xs: list) -> list:
    """list 的浅拷贝。"""
    return xs[:]


def copy_dict(d: dict) -> dict:
    """dict 的浅拷贝。"""
    return d.copy()


def copy_set(s: set) -> set:
    """set 的浅拷贝。"""
    return set(s)


def _deepcopy_memo(x: Any, memo: dict) -> Any:
    if isinstance(x, list):
        key = id(x)
        if key in memo:
            return memo[key]
        out: list = []
        memo[key] = out
        i: int = 0
        while i < len(x):
            out.append(_deepcopy_memo(x[i], memo))
            i += 1
        return out
    if isinstance(x, dict):
        key = id(x)
        if key in memo:
            return memo[key]
        out_d: dict = {}
        memo[key] = out_d
        for k in x:
            nk = _deepcopy_memo(k, memo)
            out_d[nk] = _deepcopy_memo(x[k], memo)
        return out_d
    if isinstance(x, set):
        key = id(x)
        if key in memo:
            return memo[key]
        out_s: set = set()
        memo[key] = out_s
        for v in x:
            out_s.add(_deepcopy_memo(v, memo))
        return out_s
    if isinstance(x, tuple):
        items: list = []
        changed = False
        for item in x:
            ni = _deepcopy_memo(item, memo)
            if ni is not item:
                changed = True
            items.append(ni)
        if not changed:
            return x
        return tuple(items)
    return x


def deepcopy_list(xs: list) -> list:
    """list 的深拷贝（递归 list / dict / set / tuple，带循环引用 memo）。"""
    memo: dict = {}
    return _deepcopy_memo(xs, memo)


def deepcopy_dict(d: dict) -> dict:
    """dict 的深拷贝（键和值都递归复制）。"""
    memo: dict = {}
    return _deepcopy_memo(d, memo)


def deepcopy_set(s: set) -> set:
    """set 的深拷贝（元素递归复制）。"""
    memo: dict = {}
    return _deepcopy_memo(s, memo)


def deepcopy_any(x: Any) -> Any:
    """按运行期类型递归复制；标量/unknown 实参按原值返回。"""
    return _deepcopy_memo(x, {})


def copy(x: Any) -> Any:
    """浅拷贝入口：按运行期类型分派（list / dict / set）。

    与 CPython copy.copy 对齐：容器返回新对象（共享元素引用），
    标量/不可变/未知类型原值返回。
    """
    if isinstance(x, list):
        return copy_list(x)
    if isinstance(x, dict):
        return copy_dict(x)
    if isinstance(x, set):
        return copy_set(x)
    return x


def deepcopy(x: Any) -> Any:
    """深拷贝入口：按运行期类型递归复制（list/dict/set/tuple）。"""
    return deepcopy_any(x)
