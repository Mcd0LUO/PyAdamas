# expect: is not defined (deleted above)
# Reading a name after del in the same block is an error.
y: int = 5
del y
print(y)
