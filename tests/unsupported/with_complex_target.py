# unsupported: unsupported: with as target must be a name
class CM:
    def __enter__(self):
        return 1

    def __exit__(self, et, ev, tb):
        return False


items = [0]
with CM() as items[5]:
    pass
