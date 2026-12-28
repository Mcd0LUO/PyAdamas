# Only a matching pattern may evaluate a guard or its lambda defaults.
log: list[str] = []

def mark(tag: str) -> str:
    log.append(tag)
    return tag

def inc(v: int) -> int:
    return v + 1

def check(x: int) -> str:
    match x:
        case 1 if (lambda v=mark('guard'): v == 'guard')():
            return 'lambda'
        case 2 if any(i == 2 for i in [2]):
            return 'gen'
        case 3 if list(map(inc, [x]))[0] == 4:
            return 'map'
        case 4 if [1, 2, 3][slice(0, 2)] == [1, 2]:
            return 'slice'
        case _:
            return 'none'

print(check(1), check(2), check(3), check(4), check(5))
print(log)

# --- expect ---
# lambda gen map slice none
# ['guard']
