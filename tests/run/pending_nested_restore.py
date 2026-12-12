# P0 异常上下文（pending/current）恢复：except 体内抛出的新异常被就地接住后，
# 正在处理的原异常不能丢；随后的裸 raise 必须重抛它，而不是丢失成 RuntimeError。
# 修复前：首例静默走 except RuntimeError（打印 nested lost），带局部捕获的裸
# 重抛直接 "No active exception to reraise" 退出 1。
# 期望输出由 CPython 3.14.4 验证。

# 1) 首轮审计 nested：外层 except 里抛出并接住 TypeError，随后裸 raise。
try:
    try:
        raise ValueError("outer")
    except ValueError:
        try:
            raise TypeError("inner")
        except TypeError:
            pass
        raise
except ValueError:
    print("nested outer")
except RuntimeError:
    print("nested lost")


# 2) 两层 try 嵌套：每层 except 都先抛出/接住本地异常，再裸 raise 原异常。
try:
    try:
        try:
            raise ValueError("v")
        except ValueError as e:
            try:
                raise TypeError("t1")
            except TypeError:
                pass
            print("inner", e)
            raise
    except ValueError as e:
        print("middle", e)
        try:
            raise TypeError("t2")
        except TypeError:
            pass
        raise
except ValueError as e:
    print("outer", e)


# 3) 普通 except 的裸重抛：局部捕获不改变要重抛的对象。
try:
    try:
        raise ValueError("orig")
    except ValueError:
        try:
            raise TypeError("local")
        except TypeError:
            print("local handled")
        raise
except ValueError as e:
    print("reraised", e)


# 4) 抑制：except 接住后不重抛，异常不得在收尾时复活。
try:
    try:
        raise ValueError("inner")
    except ValueError:
        print("swallowed")
except ValueError:
    print("leaked")


# 5) 正常出口：try/except/else/finally 都不抛。
try:
    print("body")
except ValueError:
    print("no")
else:
    print("else")
finally:
    print("cleanup")
print("done")

# --- expect ---
# nested outer
# inner v
# middle v
# outer v
# local handled
# reraised orig
# swallowed
# body
# else
# cleanup
# done
