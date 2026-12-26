# len() on the unknown value domain (stage0 builtin AnyLen branch).
# polymorphic call sites degrade the param to unknown; len must use runtime probe pa_any_len,
# not hard-dereference the list layout (int/None raise TypeError).


def sizeof(x) -> int:
    return len(x)


print('list', sizeof([1, 2, 3]))
print('dict', sizeof({'a': 1}))
print('str', sizeof('hello'))

try:
    n = sizeof(7)
    print('int', n)
except TypeError as e:
    print('int-raises', 'has no len()' in str(e))

try:
    n = sizeof(None)
    print('none', n)
except TypeError as e:
    print('none-raises', 'has no len()' in str(e))