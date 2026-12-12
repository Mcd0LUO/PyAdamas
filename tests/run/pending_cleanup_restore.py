# P0 异常上下文（pending/current）恢复：清理代码（with 的 __exit__、finally）
# 自己抛出并就地接住的异常不能吞掉正在传播的异常。清理代码正常结束要恢复原异常，
# 抛出新异常要替代原异常，明确抑制时则丢弃原异常。
# 修复前：__exit__ 报 "reraise without a pending exception"、finally 报
# "pa_eh_rethrow: 没有待重抛的异常"，均退出 1。
# 期望输出由 CPython 3.14.4 验证（第 5 段的 return-in-finally 在 CPython 编译期
# 另发 SyntaxWarning 到 stderr，不影响 stdout 对拍）。

# 1) 首轮审计 exit_hook：__exit__ 内抛出并接住 TypeError，返回 False。
class Hook:
    def __enter__(self):
        return self

    def __exit__(self, t, v, tb):
        try:
            raise TypeError("inner")
        except TypeError:
            pass
        return False


try:
    with Hook():
        raise ValueError("outer")
except ValueError:
    print("exit outer")


# 2) 首轮审计 finally_case：异常展开经过 finally，finalbody 抛出并接住 TypeError。
try:
    try:
        raise ValueError("outer")
    finally:
        try:
            raise TypeError("local")
        except TypeError:
            pass
except ValueError:
    print("finally outer")


# 3) 清理代码抛出的新异常替代原异常：finally 与 __exit__ 两条路径。
try:
    try:
        raise ValueError("orig")
    finally:
        raise TypeError("from finally")
except TypeError as e:
    print("fin type", e)
except ValueError as e:
    print("fin value", e)


class Replacer:
    def __enter__(self):
        return self

    def __exit__(self, t, v, tb):
        raise TypeError("from exit")


try:
    with Replacer():
        raise ValueError("orig")
except TypeError as e:
    print("exit type", e)
except ValueError as e:
    print("exit value", e)


# 4) 抑制原异常：__exit__ 返回 True。
class Swallow:
    def __enter__(self):
        return self

    def __exit__(self, t, v, tb):
        return True


with Swallow():
    raise ValueError("suppressed")
print("after with")


# 5) 抑制原异常：异常路径的 finally 里 return。
def swallow() -> str:
    try:
        raise ValueError("orig")
    finally:
        return "swallowed"


print(swallow())


# 6) 正常出口：try/finally 与 with 都不抛（清理代码里的局部异常也必须收干净）。
try:
    print("body")
finally:
    print("cleanup")
with Hook():
    print("with body")
print("done")

# --- expect ---
# exit outer
# finally outer
# fin type from finally
# exit type from exit
# after with
# swallowed
# body
# cleanup
# with body
# done
