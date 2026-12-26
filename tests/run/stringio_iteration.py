# io.StringIO iteration.
#
# Previously `for line in io.StringIO(text)` reported `cannot iterate over 'StringIO'`:
# the lowerer only supported "__iter__ returns a builtin container or generator", while CPython's IOBase uses
# the classic iterator protocol "return self + __next__ = readline"; here __iter__ is
# written as a generator method as a stopgap.
import io

s = io.StringIO('a\nb\nc\n')
for line in s:
    print(line, end='')

# Iterating after EOF yields nothing (generator exhausted, readline returns empty string)
print('done')

# Empty string
for line in io.StringIO(''):
    print('never')
print('empty ok')

# The last line without a trailing newline must also be produced
for line in io.StringIO('xy'):
    print(line)

# --- expect ---
# a
# b
# c
# done
# empty ok
# xy
