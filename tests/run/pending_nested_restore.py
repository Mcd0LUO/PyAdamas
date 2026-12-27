# P0 exception context (pending/current) restore: after a new exception thrown inside an except body is caught in place,
# the original exception being handled must not be lost; a following bare raise must re-raise it, not turn into RuntimeError.
# Before the fix: the first case silently entered except RuntimeError (printed nested lost), and a bare
# re-raise with a local catch exited 1 with "No active exception to reraise".
# Expected output verified with CPython 3.14.4.

# 1) First audit nested: throw and catch TypeError inside the outer except, then bare raise.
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


# 2) Two nested try levels: each except throws/catches its local exception first, then bare-raises the original.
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


# 3) Bare re-raise in an ordinary except: a local catch does not change the object being re-raised.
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


# 4) Suppression: no re-raise after catching, the exception must not resurrect at cleanup.
try:
    try:
        raise ValueError("inner")
    except ValueError:
        print("swallowed")
except ValueError:
    print("leaked")


# 5) Normal exit: try/except/else/finally all without throwing.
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
