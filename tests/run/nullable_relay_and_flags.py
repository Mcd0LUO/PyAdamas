def relay(value: object) -> object:
    return value

it = iter([0])
a = relay(next(it,None))
b = relay(next(it,None))
print(a is None, b is None, a, b)


flags = iter([False,True])
left = next(flags,None)
right = next(flags,None)
print(left,right,left is None,right is None,bool(left),bool(right))

# --- expect ---
# False True 0 None
# False True False False False True
