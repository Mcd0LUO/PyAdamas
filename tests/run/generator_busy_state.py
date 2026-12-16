def fetch():
    try:
        next(fetch_it)
    except ValueError:
        print("busy")
    yield 4

fetch_it = fetch()
print(next(fetch_it),next(fetch_it,9))


def closing():
    try:
        closing_it.close()
    except ValueError:
        print("busy")
    yield 5

closing_it = closing()
print(next(closing_it),next(closing_it,9))


def inject():
    try:
        inject_it.throw(ValueError("x"))
    except ValueError:
        print("busy")
    yield 4

inject_it = inject()
print(next(inject_it),next(inject_it,9))


def child():
    try:
        yield 1
    finally:
        print("child")

def middle():
    try:
        yield from child()
    finally:
        print("middle")

def parent():
    try:
        yield from middle()
    finally:
        print("parent")

it = parent()
print(next(it))
it.close()
it.close()

# --- expect ---
# busy
# 4 9
# busy
# 5 9
# busy
# 4 9
# 1
# child
# middle
# parent
