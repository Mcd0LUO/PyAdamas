# expect: 'g' may not return a value on all paths
# A function with a non-None return type must return on all paths.
# Conservative: skip the whole function if it contains yield / try / match / for loops
# (prefer missing a report); only report provable forms like return / raise / full if-else.
def g(x: int) -> int:
    if x > 0:
        return x

print(g(-5))
