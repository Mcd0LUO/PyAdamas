def value() -> int:
    print("default")
    return 8

def g():
    print("yield")
    yield 7

it = g()
print(next(it,value()))
print(next(it,value()))


def clear_source():
    values.clear()
    if False:
        yield "a"

values = ["xy" * 10]
print(next(clear_source(),values[0]))


def zeros():
    yield 0

zeros_it = zeros()
print(next(zeros_it,None) is None,next(zeros_it,None) is None)


floats = iter([0.25,0.0])
print(next(floats,None),next(floats,None),next(floats,None))

# --- expect ---
# default
# yield
# 7
# default
# 8
# xyxyxyxyxyxyxyxyxyxy
# False True
# 0.25 0.0 None
