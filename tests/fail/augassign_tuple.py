# expect: unsupported: augassign on tuple[int, int]
# In-place ops on tuples are unsupported at runtime: must be rejected (used to lower to a bin op and print a wild pointer)
t = (1, 2)
t += (3,)
