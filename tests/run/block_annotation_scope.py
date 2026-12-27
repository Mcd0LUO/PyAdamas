# 419: block-level annotation declarations of the same type as a function-scope name still work (boundary tightened in 0.361).
# The tightening was 'one annotation type per name in a function scope', including block declarations;
# same name same type, nested functions, class bodies, module level and for variables are unaffected.
def same_type(flag: bool) -> int:
    c: int = 1
    if flag:
        c: int = 2
    return c


def nested() -> str:
    c: int = 1
    def inner() -> str:
        c: str = "x"
        return c
    print(c)
    return inner()


def class_body() -> int:
    c: int = 3
    class K:
        c: str = "y"
    return c + len(K().c)


def loop_var() -> int:
    total: int = 0
    for total in [1, 2]:
        pass
    return total


mod_level: str = "m"
def shadows_module() -> int:
    mod_level: int = 9
    return mod_level

print(same_type(True), same_type(False))
print(nested())
print(class_body())
print(loop_var())
print(shadows_module(), mod_level)
# --- expect ---
# 2 1
# 1
# x
# 4
# 2
# 9 m
