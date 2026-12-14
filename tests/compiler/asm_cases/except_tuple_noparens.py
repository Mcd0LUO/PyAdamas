# R48 P0：PEP 758 不带括号的多异常 except（except A, B:）的 IR/asm 逐字节钉子。
# stage0 把不带括号的类型列表构造成 TupleExpr，lower 发 const.int 0 + 逐项
# pa_exc_matches + bin.or；带括号的旧写法必须仍在同一口径（对照分支）。
def f(kind: int) -> str:
    try:
        if kind == 1:
            raise ValueError("v")
        if kind == 2:
            raise KeyError("k")
        raise TypeError("t")
    except ValueError, KeyError:
        return "vk"
    except (TypeError, IndexError):
        return "ti"
    return "none"


print(f(0), f(1), f(2), f(3))
