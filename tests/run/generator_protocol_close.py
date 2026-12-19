def g():
    try:
        yield 1
    except GeneratorExit:
        return 42

it = g()
print(next(it))
print(it.close())
print(it.close())


def ignoring():
    try:
        yield 1
    except GeneratorExit:
        yield 5

ignoring_it = ignoring()
print(next(ignoring_it))
try:
    ignoring_it.close()
except RuntimeError:
    print("ignored")
print(next(ignoring_it,8))


def failing():
    try:
        yield 1
    except GeneratorExit:
        raise ValueError("bye")

failing_it = failing()
print(next(failing_it))
try:
    failing_it.close()
except ValueError:
    print("raised")
print(next(failing_it,8))


def return_zero():
    try:
        yield 1
    except GeneratorExit:
        return 0

return_zero_it = return_zero()
print(next(return_zero_it))
print(return_zero_it.close())
print(return_zero_it.close())


def sub():
    try:
        yield 1
    finally:
        print("child")

def outer():
    try:
        yield from sub()
    finally:
        print("parent")

outer_it = outer()
print(next(outer_it))
outer_it.close()
outer_it.close()
print(next(outer_it,8))

# --- expect ---
# 1
# 42
# None
# 1
# ignored
# 8
# 1
# raised
# 8
# 1
# 0
# None
# 1
# child
# parent
# 8
