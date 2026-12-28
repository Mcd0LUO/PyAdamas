# Lambda creation and default evaluation happen at the expression site, not where
# the synthetic function declaration is hoisted.

log: list[str] = []

def mark(tag: str) -> int:
    log.append(tag)
    return 7

def show(v: int) -> int:
    log.append('show' + str(v))
    return v

# Untaken IfExp branch: default must not run.
r1: int = 1 if True else (lambda x=mark('if_untaken'): x)()
print(r1)
# Untaken BoolOp RHS: default must not run.
r2: bool = False and (lambda x=mark('and_short'): x)()
print(r2 == False)
r3: bool = True or (lambda x=mark('or_short'): x)()
print(r3 == True)
print(log)

# Taken branch: default runs exactly once.
r4: int = (lambda x=mark('taken'): x)() if True else 0
print(r4)
print(log)

# Argument order: earlier argument side effects precede the lambda default.
def add2(a: int, b: int) -> int:
    return a + b
print(add2(show(1), (lambda x=mark('arg'): x)()))
print(log)

# Loop: a fresh closure is created and defaults are evaluated each iteration.
for i in range(3):
    g = lambda x=mark('loop'): x + i
    print(g())
print(log)

# Default exceptions propagate only when the lambda expression is evaluated.
def boom() -> int:
    raise ValueError('boom')
print(0 if True else (lambda x=boom(): x)())
try:
    print((lambda x=boom(): x)())
except ValueError as e:
    print('caught', e)

# Nested lambda defaults inside another lambda body evaluate when the inner
# lambda expression runs (each outer call), not when the outer lambda is made.
def make_outer() -> object:
    return lambda: (lambda x=mark('inner'): x)()
outer = make_outer()
print(log)
print(outer())
print(outer())
print(log)

# Module-level lambda in an untaken branch also defers its default.
print(1 if True else (lambda x=mark('mod_untaken'): x)())
print(log)

# --- expect ---
# 1
# True
# True
# []
# 7
# ['taken']
# 8
# ['taken', 'show1', 'arg']
# 7
# 8
# 9
# ['taken', 'show1', 'arg', 'loop', 'loop', 'loop']
# 0
# caught boom
# ['taken', 'show1', 'arg', 'loop', 'loop', 'loop']
# 7
# 7
# ['taken', 'show1', 'arg', 'loop', 'loop', 'loop', 'inner', 'inner']
# 1
# ['taken', 'show1', 'arg', 'loop', 'loop', 'loop', 'inner', 'inner']
