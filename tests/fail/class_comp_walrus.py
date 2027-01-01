# expect: assignment expression within a comprehension cannot be used in a class body
class C:
    items = [(x := v) for v in range(3)]
