# expect: unsupported: missing required argument 'value'
def identity(value):
    return value


identity(*())
